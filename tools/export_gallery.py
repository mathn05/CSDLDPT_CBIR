"""Write a portable, data-only seed for the two CBIR tables, with no owner or credentials."""
from contextlib import closing
from pathlib import Path
import sys

from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from flower_cbir.services.database import FlowerDatabase


def export(conn, table):
    # Use PostgreSQL's round-trip formatting for real[] and its literal quoting for names.
    cols = [item.name for item in conn.execute(
        sql.SQL("SELECT * FROM {} LIMIT 0").format(sql.Identifier(table))).description]
    names = sql.SQL(', ').join(map(sql.Identifier, cols))
    quoted = sql.SQL(', ').join(sql.SQL('quote_literal({}::text)').format(sql.Identifier(c)) for c in cols)
    rows = conn.execute(sql.SQL('SELECT {} FROM {} ORDER BY image_id').format(
        quoted, sql.Identifier(table))).fetchall()
    prefix = sql.SQL("INSERT INTO {} ({}) VALUES").format(sql.Identifier(table), names).as_string(conn)
    for i in range(0, len(rows), 100):
        yield prefix
        yield ',\n'.join('(' + ','.join(row) + ')' for row in rows[i:i+100]) + ';'


def main():
    with closing(FlowerDatabase()) as db, db.conn.transaction():
        db.conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        db.conn.execute('SET LOCAL extra_float_digits = 3')
        db.load_index()
        lines = [
            '-- Run once after schema.sql in an empty CBIR schema. Only current gallery data.',
            'BEGIN;',
            'DO $$ BEGIN IF EXISTS (SELECT FROM flower_images) THEN',
            "    RAISE EXCEPTION 'Load only into an empty gallery';",
            'END IF; END $$;',
            *export(db.conn, 'flower_images'),
            *export(db.conn, 'flower_features'),
            "SELECT setval(pg_get_serial_sequence('flower_images','image_id'), max(image_id), true) FROM flower_images;",
            'COMMIT;',
        ]
    output = ROOT / 'database/flower_data.sql'
    output.write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
    print(output)


if __name__ == '__main__':
    main()
