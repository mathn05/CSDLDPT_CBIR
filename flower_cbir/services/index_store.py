"""Publish one complete gallery. DDL and changes to both tables commit together."""
import numpy as np

from flower_cbir.core.contract import fingerprint, verify_contract
from flower_cbir.core.schema import feature_columns, validate_features
from flower_cbir.services.database import current_layout, extraction_digest
from flower_cbir.settings import PROJECT_ROOT, load_config


SQL_DIR = PROJECT_ROOT / 'database'


def prepare_tables(conn, schema, migrate):
    if current_layout(conn, schema):
        return {}
    tables = {row[0] for row in conn.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema=%s", (schema,)
    )}
    previous = {}
    legacy = {'flower_images', 'flower_features', 'feature_normalization', 'normalized_features',
              'cbir_index_entries', 'cbir_index_versions', 'retrieval_history'}
    if tables & legacy:
        if not migrate or not legacy.issubset(tables):
            raise ValueError('Legacy database. Back it up and follow the migration instructions in README.')
        conn.execute((SQL_DIR / 'migrations/20261224_current_only.sql').read_text(encoding='utf-8'))
        old = conn.execute('SELECT source_pixel_sha256, image_id FROM previous_ids').fetchall()
        previous = dict(old)
        if len(previous) != len(old) or None in previous:
            raise ValueError('Invalid or repeated legacy source identities. Migration cancelled.')
    conn.execute((SQL_DIR / 'schema.sql').read_text(encoding='utf-8'))
    if previous:
        conn.execute("SELECT setval(pg_get_serial_sequence('flower_images','image_id'), %s)",
                     (max(previous.values()),))
    return previous


def publish_index(repository, data, *, migrate=False):
    raw = validate_features(data['raw_features'])
    records = data['records']
    size = load_config()['dataset']['expected_count']
    sources = {source for _, source, _ in records}
    names = {name for name, _, _ in records}
    if raw.shape != (size, 163) or len(records) != size or len(sources) != size or len(names) != size:
        raise ValueError('Refusing a partial gallery or duplicate images.')
    contract_hash = fingerprint(verify_contract(data['contract']))
    conn = repository.conn
    with repository.lock, conn.transaction():
        conn.execute("SET LOCAL lock_timeout = '15s'")
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('cbir_publish_index'))")
        previous = prepare_tables(conn, repository.schema, migrate)
        conn.execute('LOCK TABLE flower_images, flower_features IN SHARE ROW EXCLUSIVE MODE')
        ids = dict(conn.execute('SELECT source_pixel_sha256, image_id FROM flower_images').fetchall())
        if previous:
            with conn.cursor() as cur:
                cur.executemany("""
                    INSERT INTO flower_images (image_id, filename, source_pixel_sha256)
                    VALUES (%s, %s, %s)
                """, [(previous[src], name, src) for name, src, _ in records if src in previous])
            ids = {src: previous[src] for src in sources & previous.keys()}
        # Retain IDs on rename. Replace a changed RGB source even if it reuses a filename.
        conn.execute('DELETE FROM flower_images WHERE NOT (source_pixel_sha256 = ANY(%s))',
                     (list(sources),))
        with conn.cursor() as cur:
            cur.executemany('UPDATE flower_images SET filename=%s WHERE image_id=%s AND filename<>%s',
                            [(name, ids[src], name) for name, src, _ in records if src in ids])
            cur.executemany('INSERT INTO flower_images (filename, source_pixel_sha256) VALUES (%s, %s)',
                            [(name, src) for name, src, _ in records if src not in ids])
        conn.execute('SET CONSTRAINTS ALL IMMEDIATE')
        ids = dict(conn.execute('SELECT source_pixel_sha256, image_id FROM flower_images').fetchall())
        batch = []
        for (_, source, image), vector in zip(records, raw):
            digest = extraction_digest(contract_hash, source, image, vector)
            batch.append((ids[source], *feature_columns(vector), digest))
        with conn.cursor() as cur:
            cur.executemany("""
                INSERT INTO flower_features (
                    image_id, hs_histogram, v_histogram, lab_mean, lab_std, lbp_histogram,
                    circularity, solidity, aspect_ratio, rotated_extent, radial_spectrum, iap, iep,
                    extraction_sha256
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (image_id) DO UPDATE SET
                    hs_histogram=EXCLUDED.hs_histogram, v_histogram=EXCLUDED.v_histogram,
                    lab_mean=EXCLUDED.lab_mean, lab_std=EXCLUDED.lab_std,
                    lbp_histogram=EXCLUDED.lbp_histogram, circularity=EXCLUDED.circularity,
                    solidity=EXCLUDED.solidity, aspect_ratio=EXCLUDED.aspect_ratio,
                    rotated_extent=EXCLUDED.rotated_extent, radial_spectrum=EXCLUDED.radial_spectrum,
                    iap=EXCLUDED.iap, iep=EXCLUDED.iep, extraction_sha256=EXCLUDED.extraction_sha256
            """, batch)
        # Read back in the same transaction, including the actual PNG and extractor checks.
        loaded = repository.load_index()
        by_name = {name: i for i, (name, _, _) in enumerate(records)}
        if any(m['filename'] not in by_name or
               not np.array_equal(raw[by_name[m['filename']]], vector)
               for m, vector in zip(loaded['metadata'], loaded['raw_features'])):
            raise ValueError('Database round trip changed the staged gallery.')
    return {'images': size, 'features': len(batch), 'dimensions': raw.shape[1]}
