"""Storage for users, sessions and the sign-in audit trail.

Two back ends, chosen at start-up:

  postgres  when the database settings are present (HOST, PORT, DB, USER, PASSWORD, the same ones the rest of the
            app uses). Accounts then live in the `users` table of that database, so the live app and the sandbox
            share them and they survive any redeploy. Sessions and the activity log sit beside it in
            `auth_sessions` and `auth_events`.
  sqlite    otherwise (local development, tests): auth.sqlite3 next to jobs.sqlite3.

Force one with AUTH_BACKEND=postgres or AUTH_BACKEND=sqlite. Override the SQLite path with AUTH_DB_PATH.

The rest of the package writes plain SQL with `?` placeholders and reads rows by column name; this module hides
the difference between the two databases.
"""
import logging
import os
import sqlite3
import threading
import time
from contextlib import contextmanager

logger = logging.getLogger(__name__)

DB_ENV_VAR = 'AUTH_DB_PATH'
BACKEND_ENV_VAR = 'AUTH_BACKEND'

ROLES = ('admin', 'manager', 'analyst')


class IntegrityError(Exception):
    """A value that must be unique (such as a user name) already exists."""


def app_source() -> str:
    """Which copy of the app this is. Sessions and log lines carry it, so a sandbox sign-in is never valid on the
    live app, although both read the same accounts."""
    return 'sandbox' if os.environ.get('APP_ENV', '').strip().lower() == 'sandbox' else 'live'


# ------------------------------------------------------------------ which database
_UNSET = object()
_settings_cache = _UNSET


def reset_cache() -> None:
    """Forget the remembered database settings (used by tests)."""
    global _settings_cache
    _settings_cache = _UNSET


def _postgres_settings() -> dict | None:
    """Connection settings from the environment, or None when they are not all there. Read once: looking at the
    environment (and any .env file) on every request would be wasted work."""
    global _settings_cache
    if _settings_cache is _UNSET:
        try:
            from toolbox.utils.credential import Credential

            credential = Credential()
            _settings_cache = {
                'host': credential.host, 'port': credential.port, 'dbname': credential.database,
                'user': credential.user, 'password': credential.password,
            }
        except Exception:
            _settings_cache = None
    return _settings_cache


def backend() -> str:
    forced = os.environ.get(BACKEND_ENV_VAR, '').strip().lower()
    if forced in ('sqlite', 'postgres'):
        return forced
    return 'postgres' if _postgres_settings() else 'sqlite'


def describe() -> str:
    """Where accounts are kept, for the start-up log (never the password)."""
    if backend() == 'postgres':
        settings = _postgres_settings() or {}
        return f"postgres {settings.get('host')}:{settings.get('port')}/{settings.get('dbname')} (table users)"
    return f'sqlite {db_path()}'


def db_path() -> str:
    override = os.environ.get(DB_ENV_VAR)
    if override:
        os.makedirs(os.path.dirname(override) or '.', exist_ok=True)
        return override
    # Same folder as the job history. Imported here so this module can be loaded without the job tracker.
    from toolbox.job_tracker.store import DB_PATH as JOBS_DB_PATH

    return os.path.join(os.path.dirname(JOBS_DB_PATH), 'auth.sqlite3')


# ------------------------------------------------------------------ schema
# One definition of each table, written so that it runs on both databases.
_TABLES = {
    'users': """
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('admin', 'manager', 'analyst')),
            password_hash TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1,
            must_change_password INTEGER NOT NULL DEFAULT 0,
            failed_attempts INTEGER NOT NULL DEFAULT 0,
            locked_until TEXT,
            created_at TEXT NOT NULL,
            created_by TEXT,
            updated_at TEXT NOT NULL,
            last_login_at TEXT
        )""",
    'auth_sessions': """
        CREATE TABLE IF NOT EXISTS auth_sessions (
            token_hash TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            ip TEXT,
            user_agent TEXT,
            source TEXT NOT NULL DEFAULT 'live'
        )""",
}
_EVENTS_SQLITE = """
    CREATE TABLE IF NOT EXISTS auth_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        at TEXT NOT NULL, event TEXT NOT NULL, username TEXT, actor TEXT, ip TEXT, detail TEXT,
        source TEXT NOT NULL DEFAULT 'live'
    )"""
_EVENTS_POSTGRES = """
    CREATE TABLE IF NOT EXISTS auth_events (
        id BIGSERIAL PRIMARY KEY,
        at TEXT NOT NULL, event TEXT NOT NULL, username TEXT, actor TEXT, ip TEXT, detail TEXT,
        source TEXT NOT NULL DEFAULT 'live'
    )"""
_SERIAL = {'sqlite': 'INTEGER PRIMARY KEY AUTOINCREMENT', 'postgres': 'BIGSERIAL PRIMARY KEY'}


def _ticket_tables(kind: str) -> list[str]:
    """The ticket tables. They sit beside the accounts so a ticket can name its requester and survive a redeploy."""
    serial = _SERIAL[kind]
    return [
        f"""
    CREATE TABLE IF NOT EXISTS tickets (
        id {serial},
        title TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        type INTEGER NOT NULL DEFAULT 0,
        tool TEXT NOT NULL DEFAULT '',
        page TEXT NOT NULL DEFAULT '',
        job_id TEXT,
        reporter_rank INTEGER NOT NULL DEFAULT 2,
        rank INTEGER NOT NULL DEFAULT 2,
        status TEXT NOT NULL DEFAULT 'new',
        owner TEXT NOT NULL DEFAULT '',
        requester TEXT NOT NULL,
        requester_name TEXT NOT NULL DEFAULT '',
        client TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        first_response_at TEXT,
        resolved_at TEXT,
        requester_seen_at TEXT,
        source TEXT NOT NULL DEFAULT 'live',
        asana_gid TEXT,
        asana_url TEXT
    )""",
        f"""
    CREATE TABLE IF NOT EXISTS ticket_events (
        id {serial},
        ticket_id BIGINT NOT NULL,
        at TEXT NOT NULL,
        kind TEXT NOT NULL,
        actor TEXT NOT NULL DEFAULT '',
        actor_name TEXT NOT NULL DEFAULT '',
        body TEXT NOT NULL DEFAULT '',
        internal INTEGER NOT NULL DEFAULT 0
    )""",
    ]


_TICKET_INDEXES = (
    'CREATE INDEX IF NOT EXISTS idx_tickets_requester ON tickets(requester)',
    'CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status)',
    'CREATE INDEX IF NOT EXISTS idx_ticket_events_ticket ON ticket_events(ticket_id)',
)
_INDEXES = (
    'CREATE INDEX IF NOT EXISTS idx_auth_sessions_user ON auth_sessions(user_id)',
    'CREATE INDEX IF NOT EXISTS idx_auth_sessions_expires ON auth_sessions(expires_at)',
    'CREATE INDEX IF NOT EXISTS idx_auth_events_at ON auth_events(at)',
)
# Tables made by an earlier version (or by hand) that lack a column added since.
_ADDED_COLUMNS = (
    ('auth_sessions', 'source', "TEXT NOT NULL DEFAULT 'live'"),
    ('auth_events', 'source', "TEXT NOT NULL DEFAULT 'live'"),
    # The Asana subtask a ticket was copied to (tickets/asana.py).
    ('tickets', 'asana_gid', 'TEXT'),
    ('tickets', 'asana_url', 'TEXT'),
)

_initialised: set[str] = set()
_init_lock = threading.Lock()


def schema_sql_postgres() -> str:
    """The statements that create the tables in Postgres, for scripts/auth_postgres.sql."""
    statements = [_TABLES['users'], _TABLES['auth_sessions'], _EVENTS_POSTGRES, *_ticket_tables('postgres'),
                  *_INDEXES, *_TICKET_INDEXES, 'CREATE UNIQUE INDEX IF NOT EXISTS users_username_key ON users (username)']
    return ';\n'.join(' '.join(stmt.split()) for stmt in statements) + ';\n'


def _migrate_sqlite(conn: sqlite3.Connection) -> None:
    # Before the sign-in name could be a plain user name, the column was called email.
    for table in ('users', 'auth_events'):
        columns = {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}
        if 'email' in columns and 'username' not in columns:
            conn.execute(f'ALTER TABLE {table} RENAME COLUMN email TO username')
    # Sessions used to live in a table called sessions.
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if 'sessions' in tables and 'auth_sessions' not in tables:
        conn.execute('ALTER TABLE sessions RENAME TO auth_sessions')


def _init_sqlite(conn: sqlite3.Connection) -> None:
    _migrate_sqlite(conn)
    conn.execute(_TABLES['users'])
    conn.execute(_TABLES['auth_sessions'])
    conn.execute(_EVENTS_SQLITE)
    for statement in _ticket_tables('sqlite'):
        conn.execute(statement)
    for table, column, definition in _ADDED_COLUMNS:
        if column not in {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}:
            conn.execute(f'ALTER TABLE {table} ADD COLUMN {column} {definition}')
    for statement in (*_INDEXES, *_TICKET_INDEXES):
        conn.execute(statement)
    conn.commit()


# ------------------------------------------------------------------ SQLite
class _SqliteConn:
    """Wraps a sqlite3 connection so both databases look the same to the caller."""

    def __init__(self, raw: sqlite3.Connection):
        self.raw = raw

    def execute(self, sql: str, params=()):
        try:
            return self.raw.execute(sql, tuple(params))
        except sqlite3.IntegrityError as exc:
            raise IntegrityError(str(exc)) from exc


@contextmanager
def _connect_sqlite():
    path = db_path()
    raw = sqlite3.connect(path, timeout=5, check_same_thread=False)
    raw.row_factory = sqlite3.Row
    raw.execute('PRAGMA journal_mode=WAL')
    raw.execute('PRAGMA busy_timeout=5000')
    raw.execute('PRAGMA foreign_keys=ON')
    try:
        with _init_lock:
            if f'sqlite:{path}' not in _initialised:
                _init_sqlite(raw)
                _initialised.add(f'sqlite:{path}')
        try:
            yield _SqliteConn(raw)
            raw.commit()
        except Exception:
            raw.rollback()
            raise
    finally:
        raw.close()


# ------------------------------------------------------------------ Postgres
_pool = None
_pool_key = None
_pool_lock = threading.Lock()
_last_used: dict[int, float] = {}
_IDLE_PING_SECONDS = 20.0


def _to_postgres(sql: str) -> str:
    """The package writes `?` placeholders; psycopg2 wants %s (and a literal % doubled)."""
    return sql.replace('%', '%%').replace('?', '%s')


class _PostgresConn:
    def __init__(self, raw):
        self.raw = raw

    def execute(self, sql: str, params=()):
        import psycopg2
        import psycopg2.extras

        cursor = self.raw.cursor(cursor_factory=psycopg2.extras.DictCursor)
        try:
            cursor.execute(_to_postgres(sql), tuple(params))
        except psycopg2.errors.UniqueViolation as exc:
            cursor.close()
            raise IntegrityError(str(exc)) from exc
        return cursor


def _get_pool():
    global _pool, _pool_key
    settings = _postgres_settings()
    if not settings:
        raise RuntimeError('The database settings (HOST, PORT, DB, USER, PASSWORD) are not set, so accounts cannot be read.')
    key = (settings['host'], settings['port'], settings['dbname'], settings['user'])
    with _pool_lock:
        if _pool is None or _pool_key != key:
            from psycopg2.pool import ThreadedConnectionPool

            size = max(2, int(os.environ.get('AUTH_DB_POOL', '5') or 5))
            _pool = ThreadedConnectionPool(1, size, connect_timeout=5, application_name='sda-toolbox-auth', **settings)
            _pool_key = key
            _initialised.discard('postgres')
        return _pool


def _checkout(pool):
    """A live connection from the pool. One that sat idle a while is tested first, so a server that dropped it
    in the meantime costs a reconnect, not a failed sign-in."""
    raw = pool.getconn()
    idle = time.monotonic() - _last_used.get(id(raw), 0.0)
    if raw.closed or idle > _IDLE_PING_SECONDS:
        try:
            cursor = raw.cursor()
            cursor.execute('SELECT 1')
            cursor.close()
            raw.rollback()
        except Exception:
            pool.putconn(raw, close=True)
            raw = pool.getconn()
    return raw


def _init_postgres(raw) -> None:
    """Create what is missing. A statement the database user may not run is logged and skipped, so a database
    where an administrator already made the tables still works."""
    statements = [_TABLES['users'], _TABLES['auth_sessions'], _EVENTS_POSTGRES, *_ticket_tables('postgres'),
                  *_INDEXES, *_TICKET_INDEXES, 'CREATE UNIQUE INDEX IF NOT EXISTS users_username_key ON users (username)']
    statements += [f'ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {definition}'
                   for table, column, definition in _ADDED_COLUMNS]
    cursor = raw.cursor()
    for statement in statements:
        try:
            cursor.execute(statement)
            raw.commit()
        except Exception as exc:
            raw.rollback()
            logger.warning('auth: could not run "%s": %s', ' '.join(statement.split())[:70], str(exc).strip().splitlines()[0])
    cursor.close()


@contextmanager
def _connect_postgres():
    pool = _get_pool()
    raw = _checkout(pool)
    broken = False
    try:
        with _init_lock:
            if 'postgres' not in _initialised:
                _init_postgres(raw)
                _initialised.add('postgres')
        try:
            yield _PostgresConn(raw)
            raw.commit()
        except Exception as exc:
            try:
                raw.rollback()
            except Exception:
                broken = True
            import psycopg2

            if isinstance(exc, (psycopg2.OperationalError, psycopg2.InterfaceError)):
                broken = True
            raise
    finally:
        _last_used[id(raw)] = time.monotonic()
        pool.putconn(raw, close=broken or bool(raw.closed))


# ------------------------------------------------------------------ the one entry point
@contextmanager
def connect():
    """A transaction: committed when the block ends, rolled back if it raises."""
    manager = _connect_postgres() if backend() == 'postgres' else _connect_sqlite()
    with manager as conn:
        yield conn


def insert_id(conn, sql: str, params=()) -> int:
    """Run an INSERT into a table with a serial `id` and return the new id, on either database."""
    if backend() == 'postgres':
        row = conn.execute(sql + ' RETURNING id', params).fetchone()
        return int(row['id'])
    return int(conn.execute(sql, params).lastrowid)
