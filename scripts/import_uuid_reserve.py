"""One-off: copy the UUID reserve from a SQLite file (uuid_cache.db) into the live Postgres `uuid_reserve` table.

Why only this table: job history and incidents start empty on the hosted app, on purpose. The UUID reserve is
different. It is the register of UUIDs the UUID tools have already reported as available. If it starts empty, a UUID
reserved before the move but not yet in the MLoS could be reported available a second time. Importing it closes
that gap. If you are sure no such UUIDs are outstanding, you can skip this script.

It only reads the SQLite file (opened read-only) and only inserts. A UUID already in Postgres is left alone, so it
is safe to run twice. By default it is a dry run: it prints what it would do and writes nothing.

    python scripts/import_uuid_reserve.py --sqlite path/to/uuid_cache.db            # dry run
    python scripts/import_uuid_reserve.py --sqlite path/to/uuid_cache.db --apply    # write

The database settings (HOST, PORT, DB, USER, PASSWORD) come from your .env, the same ones the app uses. Nothing is
printed about them except the host and database name.

Where is the SQLite file? In Docker it is /app/src/toolbox/data/uuid_cache.db inside the app container (the
job-tracker-data volume). Copy it out first:
    docker cp sda-toolbox-api:/app/src/toolbox/data/uuid_cache.db ./uuid_cache.db
"""
import argparse
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'src'))

BATCH = 5000


def read_rows(path: str) -> list[tuple[str, str]]:
    if not os.path.isfile(path):
        sys.exit(f'No such file: {path}')
    # mode=ro: this script can never change the SQLite file.
    conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=10)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if 'uuid_reserve' not in tables:
            sys.exit(f'{path} has no uuid_reserve table (tables found: {", ".join(sorted(tables)) or "none"}).')
        cols = {r[1] for r in conn.execute('PRAGMA table_info(uuid_reserve)')}
        if 'uuid' not in cols:
            sys.exit('uuid_reserve in that file has no uuid column.')
        if 'created_at' in cols:
            rows = conn.execute('SELECT uuid, created_at FROM uuid_reserve').fetchall()
        else:
            rows = [(u, None) for (u,) in conn.execute('SELECT uuid FROM uuid_reserve')]
    finally:
        conn.close()
    clean: dict[str, str] = {}
    for uuid, created in rows:
        uuid = (uuid or '').strip()
        if uuid and uuid not in clean:
            clean[uuid] = (created or '').strip() or '1970-01-01 00:00:00'
    return list(clean.items())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--sqlite', required=True, help='path to a copy of uuid_cache.db')
    ap.add_argument('--env', default='live', help="which app the rows belong to: 'live' (default) or 'sandbox'")
    ap.add_argument('--apply', action='store_true', help='write to Postgres (without it, nothing is written)')
    args = ap.parse_args()
    if args.env not in ('live', 'sandbox'):
        sys.exit("--env must be 'live' or 'sandbox'")

    rows = read_rows(args.sqlite)
    print(f'{len(rows):,} distinct UUID(s) in {args.sqlite}')

    from toolbox.job_tracker import pg  # imported late so --help works without the app's packages

    found = pg.settings()
    if not found:
        sys.exit('The database settings (HOST, PORT, DB, USER, PASSWORD) are not set. Fill in .env and run again.')
    print(f"Postgres: {found.get('host')}:{found.get('port')}/{found.get('dbname')}  (rows will be tagged env '{args.env}')")

    pg.reset_cache()
    pg.ensure_tables(('uuid_reserve',), (
        "CREATE TABLE IF NOT EXISTS uuid_reserve (env TEXT NOT NULL DEFAULT 'live', uuid TEXT NOT NULL, "
        "created_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'), "
        "PRIMARY KEY (env, uuid))",), 'uuid reserve')
    with pg.connect() as conn:
        before = conn.execute('SELECT COUNT(*) FROM uuid_reserve WHERE env = ?', (args.env,)).fetchone()[0]
    print(f"uuid_reserve already holds {before:,} row(s) for env '{args.env}'.")

    if not args.apply:
        print('Dry run: nothing written. Add --apply to import.')
        return 0
    if not rows:
        print('Nothing to import.')
        return 0

    added = 0
    for start in range(0, len(rows), BATCH):
        chunk = rows[start:start + BATCH]
        with pg.connect() as conn:
            got = conn.execute(
                'INSERT INTO uuid_reserve (env, uuid, created_at) '
                'SELECT ?, u, c FROM unnest(?::text[], ?::text[]) AS t(u, c) ON CONFLICT DO NOTHING RETURNING uuid',
                (args.env, [u for u, _ in chunk], [c for _, c in chunk])).fetchall()
        added += len(got)
        print(f'  {min(start + BATCH, len(rows)):,} / {len(rows):,} read, {added:,} added')
    with pg.connect() as conn:
        after = conn.execute('SELECT COUNT(*) FROM uuid_reserve WHERE env = ?', (args.env,)).fetchone()[0]
    print(f"Done. {added:,} added, {len(rows) - added:,} were already there. uuid_reserve now holds {after:,} row(s) "
          f"for env '{args.env}'.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
