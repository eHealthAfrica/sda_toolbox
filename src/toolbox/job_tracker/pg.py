"""Postgres plumbing for the job tracker (jobs, incidents, alert log) and the UUID reserve.

The job tracker keeps its history in SQLite files next to the app, or in the same Postgres database the rest of the
app uses. Which one is decided here, once, for every module that needs it:

  1. JOBS_BACKEND=postgres or JOBS_BACKEND=sqlite forces a choice.
  2. Otherwise an explicit file path (JOBS_DB_PATH for the job history, UUID_CACHE_DB_PATH for the UUID reserve)
     means SQLite, so a test or a one-off script that points at a file never reaches for a real database.
  3. Otherwise Postgres when the database settings (HOST, PORT, DB, USER, PASSWORD) are present, and SQLite when
     they are not.

Rows carry an `env` column (`live` or `sandbox`, from APP_ENV), so a sandbox that shares the database never mixes
with the live app's numbers.
"""
import logging
import os
import threading
import time
from contextlib import contextmanager

logger = logging.getLogger(__name__)

BACKEND_ENV_VAR = 'JOBS_BACKEND'
POOL_ENV_VAR = 'JOBS_DB_POOL'
_IDLE_PING_SECONDS = 20.0
_POOL_WAIT_SECONDS = 10.0


def app_env() -> str:
    """Which copy of the app this is: `sandbox` when APP_ENV=sandbox, otherwise `live`."""
    return 'sandbox' if os.environ.get('APP_ENV', '').strip().lower() == 'sandbox' else 'live'


# ------------------------------------------------------------------ which database
_UNSET = object()
_settings_cache = _UNSET


def reset_cache() -> None:
    """Forget the remembered database settings and close the pool (used by tests)."""
    global _settings_cache
    _settings_cache = _UNSET
    close_pool()


def settings() -> dict | None:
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


def use_postgres(path_env_var: str = 'JOBS_DB_PATH') -> bool:
    forced = os.environ.get(BACKEND_ENV_VAR, '').strip().lower()
    if forced in ('sqlite', 'postgres'):
        return forced == 'postgres'
    if os.environ.get(path_env_var):
        return False
    return settings() is not None


def describe() -> str:
    """Where the history is kept, for the start-up log (never the password)."""
    if use_postgres():
        found = settings() or {}
        return f"postgres {found.get('host')}:{found.get('port')}/{found.get('dbname')} (env {app_env()})"
    return 'sqlite'


# ------------------------------------------------------------------ SQL
def translate(sql: str, has_params: bool) -> str:
    """The code writes `?` placeholders (SQLite style); psycopg2 wants %s, and a literal % must be doubled when
    parameters are sent."""
    if not has_params:
        return sql
    return sql.replace('%', '%%').replace('?', '%s')


class PgConn:
    """A Postgres connection that answers the calls the job tracker makes on a sqlite3 connection:
    execute(sql, params) with `?` placeholders, returning a cursor whose rows read by column name or position."""

    # sqlite3.Connection has this attribute and callers set it; rows here already read by name.
    row_factory = None

    def __init__(self, raw):
        self.raw = raw

    def execute(self, sql: str, params=()):
        import psycopg2.extras

        params = tuple(params)
        cursor = self.raw.cursor(cursor_factory=psycopg2.extras.DictCursor)
        try:
            cursor.execute(translate(sql, bool(params)), params or None)
        except Exception:
            cursor.close()
            raise
        return cursor


# ------------------------------------------------------------------ the pool
class _Pool:
    """A small blocking pool. psycopg2's own pools raise at once when empty; under a burst of tool runs it is
    better to wait a moment for a free connection than to lose the record of a job."""

    def __init__(self, size: int, config: dict):
        self._config = config
        self._size = size
        self._slots = threading.BoundedSemaphore(size)
        self._idle: list = []
        self._lock = threading.Lock()
        self._last_used: dict[int, float] = {}

    def _open(self):
        import psycopg2

        return psycopg2.connect(connect_timeout=5, application_name='sda-toolbox-jobs', **self._config)

    def get(self):
        if not self._slots.acquire(timeout=_POOL_WAIT_SECONDS):
            raise RuntimeError('No free database connection for the job tracker (all are busy).')
        try:
            while True:
                with self._lock:
                    raw = self._idle.pop() if self._idle else None
                if raw is None:
                    return self._open()
                if raw.closed:
                    continue
                if time.monotonic() - self._last_used.get(id(raw), 0.0) > _IDLE_PING_SECONDS:
                    # Idle a while: the server may have dropped it. Test it, and replace it if so.
                    try:
                        cursor = raw.cursor()
                        cursor.execute('SELECT 1')
                        cursor.close()
                        raw.rollback()
                    except Exception:
                        self._discard(raw)
                        continue
                return raw
        except BaseException:
            self._slots.release()
            raise

    def put(self, raw, broken: bool = False) -> None:
        try:
            if broken or raw.closed:
                self._discard(raw)
            else:
                self._last_used[id(raw)] = time.monotonic()
                with self._lock:
                    self._idle.append(raw)
        finally:
            self._slots.release()

    def _discard(self, raw) -> None:
        self._last_used.pop(id(raw), None)
        try:
            raw.close()
        except Exception:
            pass

    def close(self) -> None:
        with self._lock:
            idle, self._idle = self._idle, []
        for raw in idle:
            self._discard(raw)


_pool: _Pool | None = None
_pool_key = None
_pool_lock = threading.Lock()


def _get_pool() -> _Pool:
    global _pool, _pool_key
    config = settings()
    if not config:
        raise RuntimeError('The database settings (HOST, PORT, DB, USER, PASSWORD) are not set, '
                           'so the job history cannot be reached.')
    key = (config['host'], config['port'], config['dbname'], config['user'])
    with _pool_lock:
        if _pool is None or _pool_key != key:
            if _pool is not None:
                _pool.close()
            try:
                size = max(2, int(os.environ.get(POOL_ENV_VAR, '4') or 4))
            except ValueError:
                size = 4
            _pool, _pool_key = _Pool(size, config), key
        return _pool


def close_pool() -> None:
    global _pool, _pool_key
    with _pool_lock:
        if _pool is not None:
            _pool.close()
        _pool, _pool_key = None, None


@contextmanager
def connect():
    """A transaction: committed when the block ends, rolled back if it raises."""
    pool = _get_pool()
    raw = pool.get()
    broken = False
    try:
        yield PgConn(raw)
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
        pool.put(raw, broken=broken or bool(raw.closed))


def ensure_tables(tables: tuple, statements: tuple, label: str) -> None:
    """Create what is missing. Does nothing when every table already exists (an administrator made them), so a
    database user without CREATE rights starts quietly. A statement the user may not run is logged and skipped."""
    with connect() as conn:
        missing = [t for t in tables if conn.execute('SELECT to_regclass(?)', (t,)).fetchone()[0] is None]
    if not missing:
        return
    logger.info('%s: creating missing tables: %s', label, ', '.join(missing))
    for statement in statements:
        try:
            with connect() as conn:
                conn.execute(statement)
        except Exception as exc:
            first = (str(exc).strip().splitlines() or [''])[0]
            logger.warning('%s: could not run "%s": %s', label, ' '.join(statement.split())[:70], first)


def tiebreak(conn, *postgres_columns: str) -> str:
    """The tail of an ORDER BY that puts rows with an equal sort value in the order they were written, newest
    first. SQLite has rowid for that; Postgres has no such column, so the columns given are used instead."""
    if isinstance(conn, PgConn):
        return ', '.join(f'{column} DESC' for column in postgres_columns)
    return 'rowid DESC'


def lock(conn, name: str) -> None:
    """Make the rest of this transaction the only one working on `name`. Two jobs that finish at the same moment
    would otherwise each see "no open incident" and open one each. SQLite takes the write lock for the whole
    database (BEGIN IMMEDIATE); Postgres takes an advisory lock that is released when the transaction ends."""
    if isinstance(conn, PgConn):
        conn.execute('SELECT pg_advisory_xact_lock(hashtext(?))', (f'sda-toolbox:{name}',)).fetchone()
    else:
        conn.execute('BEGIN IMMEDIATE')


def insert_id(conn, sql: str, params=()) -> int:
    """Run an INSERT into a table with a serial `id` and return the new id, on either database."""
    if isinstance(conn, PgConn):
        return int(conn.execute(sql + ' RETURNING id', params).fetchone()['id'])
    return int(conn.execute(sql, params).lastrowid)
