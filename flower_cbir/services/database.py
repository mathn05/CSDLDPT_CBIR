import hashlib
import json
import os
from pathlib import Path
from threading import RLock

import numpy as np
import psycopg
from psycopg import sql
from PIL import Image

from flower_cbir.core.contract import extraction_contract, file_sha256, fingerprint
from flower_cbir.core.normalization import SelectiveNormalizer
from flower_cbir.core.schema import validate_features, vector_from_columns
from flower_cbir.services.gallery import load_gallery_metadata
from flower_cbir.settings import PROJECT_ROOT, load_config


def load_database_config():
    path = PROJECT_ROOT / 'database/connection.local.json'
    if not path.is_file():
        path = PROJECT_ROOT / 'database.local.json'  # Existing installations
    if path.exists():
        config = json.loads(path.read_text(encoding='utf-8-sig'))
    elif 'CBIR_DATABASE_ENV' in os.environ and Path(os.environ['CBIR_DATABASE_ENV']).is_file():
        env_path = Path(os.environ['CBIR_DATABASE_ENV'])
        settings = {}
        for line in env_path.read_text(encoding='utf-8-sig').splitlines():
            key, separator, value = line.partition('=')
            if separator and not key.strip().startswith('#'):
                settings[key.strip()] = value.strip()
        config = {
            'host': settings.get('DB_HOST', 'localhost'),
            'port': int(settings.get('DB_PORT', '5432')),
            'dbname': settings.get('DB_NAME'),
            'user': settings.get('DB_USER'),
            'password': settings.get('DB_PASSWORD'),
            'schema': 'public',
        }
    else:
        raise ValueError('Copy database/connection.example.json to database/connection.local.json and set your PostgreSQL connection details.')

    for name, variable in [
        ('host', 'PGHOST'),
        ('port', 'PGPORT'),
        ('dbname', 'PGDATABASE'),
        ('user', 'PGUSER'),
        ('password', 'PGPASSWORD'),
    ]:
        if variable in os.environ:
            config[name] = os.environ[variable]
    if not config.get('dbname') or not config.get('user'):
        raise ValueError('PostgreSQL configuration requires dbname and user.')
    return config


def connect_database(config=None):
    config = dict(load_database_config() if config is None else config)
    schema = config.pop('schema', 'public')
    if not isinstance(schema, str) or not schema or schema.startswith('pg_') or schema == 'information_schema':
        raise ValueError('Specify the schema containing the existing tables, normally public.')
    config.setdefault('connect_timeout', 10)
    try:
        connection = psycopg.connect(**config, autocommit=True)
    except psycopg.OperationalError:
        raise RuntimeError(
            'Cannot connect to PostgreSQL. Check host, port, dbname, user and password in your database configuration, '
            'and ensure the PostgreSQL service is running.'
        ) from None
    return connection, schema


def extraction_digest(contract_hash, source_hash, image_hash, vector):
    """Bind the raw float32 values to the RGB source, the RGBA file and the extractor."""
    h = hashlib.sha256((contract_hash + source_hash + image_hash).encode('ascii'))
    h.update(np.asarray(vector, dtype='<f4').tobytes())
    return h.hexdigest()


def gallery_key(rows, metadata_path):
    """A cache key only. No history is persisted."""
    labels = file_sha256(metadata_path) if metadata_path.is_file() else None
    return fingerprint([rows, labels])


def current_layout(conn, schema):
    return conn.execute("""
        SELECT EXISTS (
            SELECT 1 FROM information_schema.columns
            WHERE table_schema = %s AND table_name = 'flower_features'
              AND column_name = 'extraction_sha256'
        )
    """, (schema,)).fetchone()[0]


class FlowerDatabase:
    """One current row per image. Rebuild the normalization once per gallery load."""

    def __init__(self, config=None):
        self.lock = RLock()
        self.conn, self.schema = connect_database(config)
        try:
            self.conn.execute(sql.SQL('SET search_path TO {}, pg_catalog').format(sql.Identifier(self.schema)))
            if self.conn.execute('SELECT current_schema()').fetchone()[0] != self.schema:
                raise ValueError('The configured PostgreSQL schema must exist.')
        except Exception:
            self.conn.close()
            raise

    def cache_key(self):
        with self.lock:
            if not current_layout(self.conn, self.schema):
                raise ValueError('Chưa có kho hai bảng. Xem phần cài đặt hoặc nâng cấp trong README.')
            rows = self.conn.execute("""
                SELECT i.image_id, i.filename, i.source_pixel_sha256, f.extraction_sha256
                FROM flower_images i LEFT JOIN flower_features f USING (image_id)
                ORDER BY i.filename
            """).fetchall()
        directory = PROJECT_ROOT / load_config()['dataset']['image_dir']
        return gallery_key(rows, directory.parent / 'metadata.json')

    def load_index(self):
        with self.lock:
            if not current_layout(self.conn, self.schema):
                raise ValueError('Expected the two-table schema. See README for setup and migration.')
            # One SELECT reads a consistent statement snapshot, even during publication.
            rows = self.conn.execute("""
                SELECT i.image_id, i.filename, i.source_pixel_sha256, f.extraction_sha256,
                       f.hs_histogram, f.v_histogram, f.lab_mean, f.lab_std, f.lbp_histogram,
                       f.circularity, f.solidity, f.aspect_ratio, f.rotated_extent,
                       f.radial_spectrum, f.iap, f.iep
                FROM flower_images i LEFT JOIN flower_features f USING (image_id)
                ORDER BY i.filename
            """).fetchall()
        config = load_config()
        directory = PROJECT_ROOT / config['dataset']['image_dir']
        names = {row[1] for row in rows}
        if (len(rows) != config['dataset']['expected_count'] or any(row[3] is None for row in rows)
                or names != {p.name for p in directory.glob('*.png')}):
            raise ValueError('Gallery and database differ or are incomplete. Run python main.py --index.')
        metadata_path = directory.parent / 'metadata.json'
        sources = {}
        if metadata_path.is_file():
            _, sources = load_gallery_metadata(directory.parent, names)
        contract = extraction_contract()
        contract_hash = fingerprint(contract)
        raw = np.stack([vector_from_columns(row[4:]) for row in rows])
        validate_features(raw)
        metadata = []
        for row, vector in zip(rows, raw):
            identity, name, source_hash, checksum = row[:4]
            source = sources.get(name, {})
            if source and source['source_pixel_sha256'] != source_hash:
                raise ValueError(f'{name}: metadata changed. Re-index the gallery.')
            path = directory / name
            image_hash = file_sha256(path)
            if extraction_digest(contract_hash, source_hash, image_hash, vector) != checksum:
                raise ValueError(f'{name}: image, vector or extractor changed. Run python main.py --index.')
            with Image.open(path) as png:
                pixels = np.asarray(png.convert('RGB'))
            metadata.append({
                **source, 'image_id': identity, 'filename': name, 'image_path': str(path),
                'source_pixel_sha256': source_hash, 'image_sha256': image_hash,
                'pixel_sha256': hashlib.sha256(pixels.tobytes()).hexdigest(),
            })
        normalizer = SelectiveNormalizer(epsilon=config['epsilon']).fit(raw)
        return {
            'metadata': metadata,
            'raw_features': raw,
            'normalized_features': normalizer.transform(raw),
            'normalizer': normalizer,
            'gallery_key': gallery_key([row[:4] for row in rows], metadata_path),
            'contract': contract,
        }

    def publish_index(self, data, *, migrate=False):
        from flower_cbir.services.index_store import publish_index
        return publish_index(self, data, migrate=migrate)

    def close(self):
        with self.lock:
            self.conn.close()
