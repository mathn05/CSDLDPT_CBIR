"""Small isolated gallery tests. Set CBIR_TEST_POSTGRES=1 to run PostgreSQL cases."""
import os
import shutil
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import numpy as np
from psycopg import errors, sql

from flower_cbir.services import database, index_dataset, index_store
from flower_cbir.services.search import FlowerSearchEngine
from flower_cbir.settings import PROJECT_ROOT, load_config


@unittest.skipUnless(os.getenv('CBIR_TEST_POSTGRES') == '1', 'requires a local PostgreSQL connection')
class CurrentGalleryTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.images = self.root / 'dataset/images'
        self.images.mkdir(parents=True)
        self.originals = self.root / 'dataset/originals'
        self.originals.mkdir()
        self.names = [p.name for p in sorted((PROJECT_ROOT / 'dataset/images').glob('*.png'))[:6]]
        for name in self.names:
            self.copy_photo(name)
        config = load_config()
        db_config = database.load_database_config()
        config['dataset']['expected_count'] = len(self.names)
        for module in (database, index_dataset, index_store):
            stack.enter_context(patch.object(module, 'load_config', return_value=config))
        for module in (database, index_dataset):
            stack.enter_context(patch.object(module, 'PROJECT_ROOT', self.root))
        # Isolate the DB tests from label taxonomy checks, covered in test_gallery_metadata.
        stack.enter_context(patch.object(index_dataset, 'load_gallery_metadata', self.source_records))
        # Open a connection before overriding its search path to a new, rollback-only schema.
        self.db = database.FlowerDatabase(db_config)
        stack.callback(self.db.close)
        stack.enter_context(self.db.conn.transaction(force_rollback=True))
        self.db.schema = 'cbir_test_' + uuid4().hex
        schema = sql.Identifier(self.db.schema)
        self.db.conn.execute(sql.SQL('CREATE SCHEMA {}').format(schema))
        self.db.conn.execute(sql.SQL('SET LOCAL search_path TO {}, pg_catalog').format(schema))
        self.batch = index_dataset.build_index()
        self.db.publish_index(self.batch)

    def copy_photo(self, name):
        for folder in (self.images, self.originals):
            shutil.copyfile(PROJECT_ROOT / 'dataset' / folder.name / name, folder / name)

    def source_records(self, _folder, names):
        import hashlib
        from PIL import Image
        records = {}
        for name in names:
            with Image.open(self.originals / name) as image:
                records[name] = dict(source_pixel_sha256=hashlib.sha256(image.tobytes()).hexdigest())
        return None, records

    def test_no_sidecar_mask_or_labels_required_for_search(self):
        index = self.db.load_index()
        self.assertEqual(index['gallery_key'], self.db.cache_key())
        np.testing.assert_array_equal(index['raw_features'], self.batch['raw_features'])
        engine = FlowerSearchEngine(index)
        for source in (self.images, self.originals):
            found = engine.search(source / self.names[0])
            self.assertEqual(found['query_info']['segmentation']['method'], 'gallery_alpha')
            self.assertEqual(found['results'][0]['similarity'], 1)
            self.assertEqual(len(found['results']), 5)

    def test_rename_reuses_id_and_replacement_drops_stale_rows(self):
        before = self.db.load_index()['metadata']
        for folder in (self.images, self.originals):
            (folder / self.names[0]).rename(folder / 'renamed_001.png')
            (folder / self.names[1]).unlink()
        self.copy_photo('mao_luong_007.png')
        self.db.publish_index(index_dataset.build_index())
        after = {m['filename']: m['image_id'] for m in self.db.load_index()['metadata']}
        self.assertEqual(after['renamed_001.png'], before[0]['image_id'])
        self.assertNotIn(before[1]['image_id'], after.values())
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM flower_features').fetchone()[0], 6)

    def test_reject_partial_batch_and_rollback_bad_checksum(self):
        key = self.db.cache_key()
        with self.assertRaises(ValueError):
            self.db.publish_index(dict(self.batch, records=self.batch['records'][:-1]))
        records = self.batch['records'].copy()
        name, source, _ = records[0]
        records[0] = (name, source, '0' * 64)
        with self.assertRaisesRegex(ValueError, 'extractor changed'):
            self.db.publish_index(dict(self.batch, records=records))
        self.assertEqual(key, self.db.cache_key())
        self.db.load_index()

    def test_constraints_and_tampering(self):
        for invalid in ('lab_mean[1]=NULL', "circularity='NaN'", "iap='{}'", 'hs_histogram[1]=2'):
            with self.assertRaises(errors.CheckViolation), self.db.conn.transaction():
                self.db.conn.execute('UPDATE flower_features SET ' + invalid)
        self.db.conn.execute('UPDATE flower_features SET circularity=0')
        with self.assertRaisesRegex(ValueError, 'extractor changed'):
            self.db.load_index()
