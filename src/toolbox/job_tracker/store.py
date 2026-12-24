import atexit
import logging
import os
import sqlite3
import tempfile
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from toolbox.utils import workspace
from toolbox.job_tracker import alerts, incidents, pg, stats

# What this is: a small, deliberately separate SQLite store that persists
# the Dashboard's Active/Completed/Failed job history server-side, so it
# survives a page reload and is shared across every user of this single
# cloud instance — replacing the earlier React-only tracker
# (src/frontend/src/state/jobTracker.tsx), which reset to zero on every
# refresh and was invisible to anyone else. This is intentionally NOT part
# of toolbox/models/db/models.py — those are SQLAlchemy/GeoAlchemy2 models
# over the external Postgres/PostGIS boundary database (config.yaml's
# `datasets` block); this is a small operational log with nothing spatial
# in it, so a lightweight stdlib-sqlite3 file fits it better than pulling
# that table into the PostGIS schema or standing up a second Postgres
# connection just for it.
#
# Rows are written automatically by JobLoggingMiddleware (see middleware.py)
# for every request that hits a known tool endpoint — no page has to
# remember to report anything, which is exactly why "automatic backend
# middleware" was picked over a frontend-reported design.
#
# Reliability upgrade: each finished job now also records WHY it failed
# (category, error type, a short detail, a fingerprint of where it crashed),
# whether it was a real user job or a synthetic check, and how far it got.
# An `incidents` table turns repeated failures into one tracked episode. The
# schema change is applied by _migrate() below, which adds only the columns
# an existing jobs.sqlite3 is missing, so upgrading never needs a manual
# step and never loses history.
#
# Where the history lives: in these SQLite files (local development, tests), or in the same Postgres database the
# rest of the app uses, so a hosted copy of the app keeps its history across redeploys without a persistent
# volume. pg.py decides which (JOBS_BACKEND, else an explicit JOBS_DB_PATH, else the database settings). The
# tables carry an `env` column (`live` or `sandbox`, from APP_ENV) so two copies of the app that share one
# database never count each other's runs. scripts/jobs_postgres.sql creates the Postgres tables.

logger = logging.getLogger(__name__)

DB_ENV_VAR = 'JOBS_DB_PATH'
ERROR_DETAIL_LIMIT = 2000
DATA_WARNING_LIMIT = 500


@workspace
def _default_data_dir(folder: str = None) -> str:
    # Same __file__-relative resolution toolbox/utils/logger.py uses for
    # `logs/` (see toolbox/utils/workspace.py's `workspace` decorator) — this
    # lands at <installed-package>/data at runtime, i.e. /app/src/toolbox/data
    # in the Docker image, a sibling of .../toolbox/logs. Mount a volume over
    # it the same way docker-compose.yml already does for logs/ so the job
    # history survives `docker compose down`/container recreation.
    data_dir = os.path.join(folder, 'data')
    os.makedirs(data_dir, exist_ok=True)
    return data_dir


def _resolve_db_path() -> str:
    override = os.environ.get(DB_ENV_VAR)
    if override:
        os.makedirs(os.path.dirname(override) or '.', exist_ok=True)
        return override
    try:
        return os.path.join(_default_data_dir(), 'jobs.sqlite3')
    except OSError:
        # A read-only image with no data folder. Only the SQLite fallback needs a file, so use a scratch one.
        scratch = os.path.join(tempfile.gettempdir(), 'sda-toolbox-data')
        os.makedirs(scratch, exist_ok=True)
        return os.path.join(scratch, 'jobs.sqlite3')


DB_PATH = _resolve_db_path()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    tool TEXT NOT NULL,
    label TEXT NOT NULL,
    method TEXT NOT NULL,
    path TEXT NOT NULL,
    status TEXT NOT NULL,
    status_code INTEGER,
    client_host TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    duration_ms INTEGER,
    error TEXT
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_jobs_started_at ON jobs(started_at);

CREATE TABLE IF NOT EXISTS incidents (
    id TEXT PRIMARY KEY,
    tool TEXT NOT NULL,
    title TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'sev3',
    status TEXT NOT NULL DEFAULT 'open',
    error_category TEXT,
    traceback_hash TEXT,
    opened_at TEXT NOT NULL,
    acknowledged_at TEXT,
    resolved_at TEXT,
    resolved_by TEXT,
    resolution TEXT,
    runbook TEXT,
    failure_count INTEGER NOT NULL DEFAULT 1,
    first_job_id TEXT,
    last_job_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_incidents_status ON incidents(status);

CREATE TABLE IF NOT EXISTS alerts_sent (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule TEXT NOT NULL,
    tool TEXT NOT NULL DEFAULT '',
    key TEXT NOT NULL DEFAULT '',
    severity TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    channels TEXT NOT NULL DEFAULT '',
    summary TEXT
);
CREATE INDEX IF NOT EXISTS idx_alerts_sent_lookup ON alerts_sent(rule, tool, key, sent_at);
"""

# Columns added to `jobs` by the reliability upgrade. SQLite has no
# "ADD COLUMN IF NOT EXISTS", so _migrate() checks PRAGMA table_info first.
_NEW_JOB_COLUMNS = {
    'error_category': 'TEXT',
    'error_type': 'TEXT',
    'error_detail': 'TEXT',
    'traceback_hash': 'TEXT',
    'stage': 'TEXT',
    'source': "TEXT NOT NULL DEFAULT 'user'",
    'input_bytes': 'INTEGER',
    # Set when the job finished fine but its data looked wrong (toolbox/dataops).
    'data_warning': 'TEXT',
    # The id the browser chose for this run; the live log is looked up by it (joblog.py).
    'client_job_id': 'TEXT',
    # Who ran it: the signed-in user's name (toolbox/auth), empty for the canary and for runs before sign-in existed.
    'username': 'TEXT',
}

# `env` says which copy of the app wrote a row. A SQLite file belongs to one copy, so it is always 'live' there;
# the column is kept so the same queries run on both databases.
_ENV_COLUMN = "TEXT NOT NULL DEFAULT 'live'"
_ENV_TABLES = ('jobs', 'incidents', 'alerts_sent')

_JOB_COLUMNS = (
    'id, tool, label, method, path, status, status_code, started_at, ended_at, duration_ms, error, '
    'error_category, error_type, error_detail, traceback_hash, stage, source, input_bytes, data_warning, username'
)


@contextmanager
def _connect_sqlite():
    # A fresh short-lived connection per call rather than one long-lived
    # module-level connection — sqlite3 connections aren't safe to share
    # across threads by default, and FastAPI runs sync code (this module is
    # plain sqlite3, not async) in a worker thread pool, so a shared
    # connection would need check_same_thread=False plus its own locking
    # anyway. WAL + a busy_timeout instead makes concurrent open/close from
    # multiple threads (or multiple uvicorn workers, if ever run with
    # --workers > 1) safe without a bigger dependency.
    conn = sqlite3.connect(DB_PATH, timeout=5, check_same_thread=False)
    conn.execute('PRAGMA journal_mode=WAL')
    conn.execute('PRAGMA busy_timeout=5000')
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


@contextmanager
def _connect():
    """A transaction on whichever database holds the history: committed when the block ends, rolled back if it
    raises."""
    if pg.use_postgres():
        _ensure_postgres()
        with pg.connect() as conn:
            yield conn
    else:
        with _connect_sqlite() as conn:
            yield conn


# Public name for the other modules in this package (health.py).
connect = _connect

_PROCESS_STARTED = datetime.now(timezone.utc).isoformat()

# Several copies of the app can share one Postgres history (two replicas, or the old and the new one during a
# redeploy). Each process stamps the jobs it starts with its own id and keeps a heartbeat row in `job_instances`;
# a job left 'active' is only swept as interrupted once the process that started it has stopped beating (or shut
# down). The sweep runs at start-up and on every heartbeat, so a crashed replica's jobs are cleaned up by the ones
# still running without waiting for a restart. SQLite needs none of this: one process owns the file.
INSTANCE_ID = uuid.uuid4().hex


def _seconds(name: str, default: float, minimum: float) -> float:
    try:
        return max(minimum, float(os.environ.get(name, '') or default))
    except ValueError:
        return default


# How often a process beats, and how long without a beat before its active jobs count as abandoned. The gap is
# wide on purpose: a beat delayed by a busy server or a short database outage must not end someone's run. A run
# that was swept by mistake still ends with its real outcome, because finish_job overwrites the row.
HEARTBEAT_SECONDS = _seconds('JOBS_HEARTBEAT_SECONDS', 30, 0)        # 0 = no background beat (tests)
INSTANCE_STALE_SECONDS = _seconds('JOBS_INSTANCE_STALE_SECONDS', 300, 60)
INSTANCE_RETENTION_DAYS = 7


def _migrate(conn: sqlite3.Connection) -> None:
    existing = {row[1] for row in conn.execute('PRAGMA table_info(jobs)')}
    for name, ddl in _NEW_JOB_COLUMNS.items():
        if name in existing:
            continue
        try:
            conn.execute(f'ALTER TABLE jobs ADD COLUMN {name} {ddl}')
        except sqlite3.OperationalError as exc:
            # Two workers starting together can both see the column missing;
            # the loser's ALTER fails with "duplicate column name", which
            # means the column is there and is fine.
            if 'duplicate column' not in str(exc).lower():
                raise

    for table in _ENV_TABLES:
        if 'env' not in {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}:
            try:
                conn.execute(f'ALTER TABLE {table} ADD COLUMN env {_ENV_COLUMN}')
            except sqlite3.OperationalError as exc:
                if 'duplicate column' not in str(exc).lower():
                    raise
    conn.execute('CREATE INDEX IF NOT EXISTS idx_jobs_env_started ON jobs(env, started_at)')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_incidents_env_status ON incidents(env, status)')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_jobs_tool_started ON jobs(tool, started_at)')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_jobs_category ON jobs(error_category)')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_jobs_client_job_id ON jobs(client_job_id)')

    # One-off for history written before categories existed: give every failed
    # row a category from what we do know. Safe to run every start-up — it only
    # touches rows still missing one. HTTP 504 / 502 / 503 follow the same
    # mapping classify.py uses for live failures.
    conn.execute(
        """
        UPDATE jobs SET error_category = CASE
            WHEN status_code BETWEEN 400 AND 499 THEN 'user_input'
            WHEN status_code = 504 THEN 'resource'
            WHEN status_code IN (502, 503) THEN 'dependency'
            WHEN error LIKE 'interrupted%' THEN 'interrupted'
            ELSE 'code_error'
        END
        WHERE status = 'failed' AND error_category IS NULL
        """
    )


# ------------------------------------------------------------------ Postgres
# The same tables as scripts/jobs_postgres.sql, for a database where nobody made them yet. Timestamps stay text
# in UTC ISO form because the code compares and sorts them as text.
_PG_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS jobs (
        id TEXT PRIMARY KEY, tool TEXT NOT NULL, label TEXT NOT NULL, method TEXT NOT NULL, path TEXT NOT NULL,
        status TEXT NOT NULL, status_code INTEGER, client_host TEXT, started_at TEXT NOT NULL, ended_at TEXT,
        duration_ms INTEGER, error TEXT, error_category TEXT, error_type TEXT, error_detail TEXT,
        traceback_hash TEXT, stage TEXT, source TEXT NOT NULL DEFAULT 'user', input_bytes BIGINT,
        data_warning TEXT, client_job_id TEXT, username TEXT, env TEXT NOT NULL DEFAULT 'live', instance_id TEXT)""",
    """CREATE TABLE IF NOT EXISTS incidents (
        id TEXT PRIMARY KEY, tool TEXT NOT NULL, title TEXT NOT NULL, severity TEXT NOT NULL DEFAULT 'sev3',
        status TEXT NOT NULL DEFAULT 'open', error_category TEXT, traceback_hash TEXT, opened_at TEXT NOT NULL,
        acknowledged_at TEXT, resolved_at TEXT, resolved_by TEXT, resolution TEXT, runbook TEXT,
        failure_count INTEGER NOT NULL DEFAULT 1, first_job_id TEXT, last_job_id TEXT,
        env TEXT NOT NULL DEFAULT 'live')""",
    """CREATE TABLE IF NOT EXISTS alerts_sent (
        id BIGSERIAL PRIMARY KEY, rule TEXT NOT NULL, tool TEXT NOT NULL DEFAULT '', key TEXT NOT NULL DEFAULT '',
        severity TEXT NOT NULL, sent_at TEXT NOT NULL, channels TEXT NOT NULL DEFAULT '', summary TEXT,
        env TEXT NOT NULL DEFAULT 'live')""",
    'CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status)',
    'CREATE INDEX IF NOT EXISTS idx_jobs_started_at ON jobs(started_at)',
    'CREATE INDEX IF NOT EXISTS idx_jobs_tool_started ON jobs(tool, started_at)',
    'CREATE INDEX IF NOT EXISTS idx_jobs_category ON jobs(error_category)',
    'CREATE INDEX IF NOT EXISTS idx_jobs_client_job_id ON jobs(client_job_id)',
    'CREATE INDEX IF NOT EXISTS idx_jobs_env_started ON jobs(env, started_at)',
    'CREATE INDEX IF NOT EXISTS idx_incidents_status ON incidents(status)',
    'CREATE INDEX IF NOT EXISTS idx_incidents_env_status ON incidents(env, status)',
    'CREATE INDEX IF NOT EXISTS idx_alerts_sent_lookup ON alerts_sent(rule, tool, key, sent_at)',
    """CREATE TABLE IF NOT EXISTS job_instances (
        id TEXT PRIMARY KEY, env TEXT NOT NULL DEFAULT 'live', started_at TEXT NOT NULL, last_seen TEXT NOT NULL)""",
    'ALTER TABLE jobs ADD COLUMN IF NOT EXISTS instance_id TEXT',
    "CREATE INDEX IF NOT EXISTS idx_jobs_active_instance ON jobs(env, instance_id) WHERE status = 'active'",
)
_PG_TABLES = _ENV_TABLES + ('job_instances',)

_pg_ready = False
_pg_lock = threading.RLock()


def _ensure_postgres() -> None:
    """Check the tables once per process (creating any that are missing), then sweep the jobs a restart left
    'active'. If the database cannot be reached this raises, and the next call tries again."""
    global _pg_ready
    if _pg_ready:
        return
    with _pg_lock:
        if _pg_ready:
            return
        pg.ensure_tables(_PG_TABLES, _PG_STATEMENTS, 'job tracker')
        _check_instance_support()
        _pg_ready = True
        _heartbeat()
        try:
            _reconcile_stale_active_jobs(startup=True)
        except Exception:
            logger.exception('job tracker: could not sweep the jobs left active by the last run')
        _start_heartbeat_thread()


# Whether the database has what instance tracking needs (`jobs.instance_id` and `job_instances`). A database whose
# tables an administrator made from an older scripts/jobs_postgres.sql, for a user who may not ALTER them, lacks
# them: the app then works as before, and the restart sweep falls back to "started before this process".
_instances_supported = False
# Set once this process's heartbeat row is written. Jobs are stamped with INSTANCE_ID only from then on: a stamped
# job whose instance has no fresh row is fair game for the other instances' sweep.
_instance_registered = False
_heartbeat_thread: Optional[threading.Thread] = None
_heartbeat_stop = threading.Event()


def _check_instance_support() -> None:
    global _instances_supported
    with pg.connect() as conn:
        column = conn.execute(
            "SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() "
            "AND table_name = 'jobs' AND column_name = 'instance_id'").fetchone()
        if column is None:
            try:
                conn.execute('ALTER TABLE jobs ADD COLUMN IF NOT EXISTS instance_id TEXT')
                column = (1,)
            except Exception as exc:
                logger.warning('job tracker: cannot add jobs.instance_id (%s); a restart sweeps every older active '
                               'job, including those of another running copy of the app',
                               (str(exc).strip().splitlines() or [''])[0])
    if column is None:
        _instances_supported = False
        return
    with pg.connect() as conn:
        table = conn.execute("SELECT to_regclass('job_instances')").fetchone()[0]
    _instances_supported = table is not None


def _heartbeat() -> None:
    """Say this process is alive. Best effort: a missed beat only matters after INSTANCE_STALE_SECONDS."""
    global _instance_registered
    if not _instances_supported:
        return
    now = datetime.now(timezone.utc)
    try:
        with pg.connect() as conn:
            conn.execute(
                'INSERT INTO job_instances (id, env, started_at, last_seen) VALUES (?, ?, ?, ?) '
                'ON CONFLICT (id) DO UPDATE SET last_seen = EXCLUDED.last_seen',
                (INSTANCE_ID, pg.app_env(), _PROCESS_STARTED, now.isoformat()))
            conn.execute('DELETE FROM job_instances WHERE last_seen < ?',
                         ((now - timedelta(days=INSTANCE_RETENTION_DAYS)).isoformat(),))
        _instance_registered = True
    except Exception as exc:
        logger.warning('job tracker: heartbeat not recorded: %s', (str(exc).strip().splitlines() or [''])[0])


def _heartbeat_loop() -> None:
    while not _heartbeat_stop.wait(HEARTBEAT_SECONDS):
        if not pg.use_postgres():
            continue
        _heartbeat()
        try:
            _reconcile_stale_active_jobs()
        except Exception:
            logger.exception('job tracker: could not sweep the jobs of stopped instances')


def _start_heartbeat_thread() -> None:
    global _heartbeat_thread
    if HEARTBEAT_SECONDS <= 0 or (_heartbeat_thread is not None and _heartbeat_thread.is_alive()):
        return
    _heartbeat_thread = threading.Thread(target=_heartbeat_loop, name='job-tracker-heartbeat', daemon=True)
    _heartbeat_thread.start()


@atexit.register
def _sign_off() -> None:
    """On a clean shutdown, drop this process's heartbeat row so the other instances sweep anything it left active
    at once instead of after INSTANCE_STALE_SECONDS."""
    _heartbeat_stop.set()
    if not (_instance_registered and pg.use_postgres()):
        return
    try:
        with pg.connect() as conn:
            conn.execute('DELETE FROM job_instances WHERE id = ?', (INSTANCE_ID,))
    except Exception:
        pass


def init_db() -> None:
    if pg.use_postgres():
        try:
            _ensure_postgres()
        except Exception:
            logger.exception('job tracker: could not reach the database at start-up; it will try again on first use')
        return
    with _connect_sqlite() as conn:
        conn.executescript(_SCHEMA)
        _migrate(conn)


def _reconcile_stale_active_jobs(startup: bool = True) -> None:
    # Any row still 'active' at process start is, by definition, a request
    # that never got to finish in a process that no longer exists — the only
    # way that happens is the backend restarting (or crashing) mid-request.
    # That's exactly the shape of the "have to restart after an intensive
    # spatial run" issue reported separately — without this sweep, a job
    # caught by that restart would show as a permanent ghost "Active" count
    # on the Dashboard until the heat death of the universe. Runs once at
    # import time, before anything else can INSERT a fresh 'active' row.
    #
    # These rows are filed under the `interrupted` category. It is reported
    # on the Reliability page but excluded by default (see classify.py): it
    # does not count against the success rate and opens no incident, because
    # a restart says nothing about whether the tool itself works.
    #
    # In Postgres the history is shared by every copy of the app, so the sweep is limited to this copy (`env`)
    # and to jobs whose own process is gone: one stamped by another instance that has not beaten for
    # INSTANCE_STALE_SECONDS (or signed off), never this process's own. A job with no instance id comes from a
    # version of the app before instance tracking (or a database without it); for those the old rule applies, at
    # start-up only: it started before this process did.
    now = datetime.now(timezone.utc)
    error = 'interrupted — backend restarted or crashed while this job was running'
    if not pg.use_postgres():
        with _connect() as conn:
            stale_ids = [row[0] for row in conn.execute("SELECT id FROM jobs WHERE status = 'active' AND env = ?",
                                                        (pg.app_env(),))]
            conn.execute(
                "UPDATE jobs SET status = 'failed', ended_at = ?, error = ?, error_category = 'interrupted', "
                "error_type = 'Interrupted' WHERE status = 'active' AND env = ?",
                (now.isoformat(), error, pg.app_env()))
    else:
        with _connect() as conn:
            conditions, params = [], []
            if startup:
                conditions.append('(instance_id IS NULL AND started_at <= ?)' if _instances_supported
                                  else 'started_at <= ?')
                params.append(_PROCESS_STARTED)
            if _instances_supported:
                conditions.append(
                    '(instance_id IS NOT NULL AND instance_id <> ? AND NOT EXISTS ('
                    'SELECT 1 FROM job_instances i WHERE i.id = jobs.instance_id AND i.last_seen >= ?))')
                params += [INSTANCE_ID, (now - timedelta(seconds=INSTANCE_STALE_SECONDS)).isoformat()]
            if not conditions:
                return
            # One statement, so two instances sweeping at once cannot both claim a job (and both file its incident).
            stale_ids = [row[0] for row in conn.execute(
                "UPDATE jobs SET status = 'failed', ended_at = ?, error = ?, error_category = 'interrupted', "
                f"error_type = 'Interrupted' WHERE status = 'active' AND env = ? AND ({' OR '.join(conditions)}) "
                'RETURNING id',
                (now.isoformat(), error, pg.app_env(), *params)).fetchall()]
        if stale_ids:
            logger.warning('job tracker: %d job(s) left active by a stopped process marked interrupted', len(stale_ids))
    for job_id in stale_ids:
        _update_incidents(job_id)


def _update_incidents(job_id: str) -> None:
    # Incident bookkeeping is best-effort: the job row is already saved, and
    # a problem here must never turn a finished request into an error. Any
    # alert it triggers is queued on a worker thread (alerts.py) and has its
    # own try/except, so it cannot either.
    try:
        with _connect() as conn:
            event = incidents.on_job_finished(conn, job_id)
    except Exception:
        logger.exception('job tracker: could not update incidents for job %s', job_id)
        return
    if event:
        alerts.handle_incident_event(event)


logger.warning('job tracker: history is kept in %s', pg.describe())
init_db()
if not pg.use_postgres():
    _reconcile_stale_active_jobs(startup=True)


def start_job(
    tool: str,
    label: str,
    method: str,
    path: str,
    client_host: Optional[str],
    source: str = 'user',
    input_bytes: Optional[int] = None,
    client_job_id: Optional[str] = None,
    username: Optional[str] = None,
) -> str:
    job_id = str(uuid.uuid4())
    started_at = datetime.now(timezone.utc).isoformat()
    columns = ('id, tool, label, method, path, status, client_host, started_at, source, input_bytes, '
               'client_job_id, username, env')
    values = [job_id, tool, label, method, path, 'active', client_host, started_at, source, input_bytes, client_job_id,
              username, pg.app_env()]
    with _connect() as conn:
        # _connect() has made sure of the Postgres tables by now, so these flags are current.
        if pg.use_postgres() and _instances_supported and _instance_registered:
            columns += ', instance_id'
            values.append(INSTANCE_ID)
        conn.execute(f"INSERT INTO jobs ({columns}) VALUES ({', '.join('?' for _ in values)})", values)
    return job_id


def get_status_by_client_id(client_job_id: str) -> Optional[str]:
    """'active' | 'completed' | 'failed' for the run the browser tagged with
    this id, or None when no such run has been recorded (yet)."""
    with _connect() as conn:
        row = conn.execute(
            'SELECT status FROM jobs WHERE client_job_id = ? AND env = ? ORDER BY started_at DESC LIMIT 1',
            (client_job_id, pg.app_env())
        ).fetchone()
    return row[0] if row else None


def get_run_by_client_id(client_job_id: str) -> Optional[dict]:
    """{'status': 'active' | 'completed' | 'failed', 'stage': str | None} for the
    run the browser tagged with this id, or None when no such run is recorded.
    `stage` is the last thing the tool reported with report_stage()."""
    with _connect() as conn:
        row = conn.execute(
            'SELECT status, stage FROM jobs WHERE client_job_id = ? AND env = ? ORDER BY started_at DESC LIMIT 1',
            (client_job_id, pg.app_env())
        ).fetchone()
    return {'status': row[0], 'stage': row[1]} if row else None


def set_stage(job_id: str, stage: str) -> None:
    with _connect() as conn:
        conn.execute('UPDATE jobs SET stage = ? WHERE id = ?', (stage[:100], job_id))


def finish_job(
    job_id: str,
    status: str,
    status_code: Optional[int],
    error: Optional[str] = None,
    *,
    error_category: Optional[str] = None,
    error_type: Optional[str] = None,
    error_detail: Optional[str] = None,
    traceback_hash: Optional[str] = None,
    data_warning: Optional[str] = None,
) -> None:
    ended_at = datetime.now(timezone.utc).isoformat()
    if error_detail is not None:
        error_detail = error_detail[:ERROR_DETAIL_LIMIT]
    with _connect() as conn:
        row = conn.execute('SELECT started_at FROM jobs WHERE id = ?', (job_id,)).fetchone()
        duration_ms = None
        if row:
            try:
                started = datetime.fromisoformat(row[0])
                duration_ms = int((datetime.now(timezone.utc) - started).total_seconds() * 1000)
            except ValueError:
                duration_ms = None
        conn.execute(
            'UPDATE jobs SET status = ?, status_code = ?, ended_at = ?, duration_ms = ?, error = ?, '
            'error_category = ?, error_type = ?, error_detail = ?, traceback_hash = ?, data_warning = ? WHERE id = ?',
            (status, status_code, ended_at, duration_ms, error,
             error_category, error_type, error_detail, traceback_hash,
             data_warning[:DATA_WARNING_LIMIT] if data_warning else None, job_id),
        )
    _update_incidents(job_id)


def get_summary() -> dict:
    with _connect() as conn:
        rows = conn.execute('SELECT status, COUNT(*) FROM jobs WHERE env = ? GROUP BY status', (pg.app_env(),)).fetchall()
    counts = {'active': 0, 'completed': 0, 'failed': 0}
    for status, count in rows:
        if status in counts:
            counts[status] = count
    counts['total'] = sum(counts.values())
    return counts


def get_recent(
    limit: int = 20,
    status: Optional[str] = None,
    tool: Optional[str] = None,
    category: Optional[str] = None,
    source: Optional[str] = None,
    has_warning: bool = False,
) -> list[dict]:
    limit = max(1, min(limit, 200))
    where, params = ['env = ?'], [pg.app_env()]
    for column, value in (('status', status), ('tool', tool), ('error_category', category), ('source', source)):
        if value:
            where.append(f'{column} = ?')
            params.append(value)
    if has_warning:
        # Runs that finished with a data-check warning (the X-Data-Warning header, stored by finish_job).
        where.append("data_warning IS NOT NULL AND data_warning != ''")
    clause = f"WHERE {' AND '.join(where)}" if where else ''
    with _connect() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            f'SELECT {_JOB_COLUMNS} FROM jobs {clause} ORDER BY started_at DESC LIMIT ?',
            (*params, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def get_stats(window: str = '30d', tool: Optional[str] = None, include_canary: bool = False) -> dict[str, Any]:
    with _connect() as conn:
        return stats.compute_stats(conn, window=window, tool=tool, include_canary=include_canary)


def get_comparison(window: str = '30d', tool: Optional[str] = None, include_canary: bool = False) -> dict[str, Any]:
    """The window and the same-length window before it (see stats.compute_comparison)."""
    with _connect() as conn:
        return stats.compute_comparison(conn, window=window, tool=tool, include_canary=include_canary)


def get_incidents(status: str = 'all', tool: Optional[str] = None, limit: int = 50) -> list[dict[str, Any]]:
    with _connect() as conn:
        return incidents.list_incidents(conn, status=status, tool=tool, limit=limit)


def patch_incident(incident_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    with _connect() as conn:
        incident, resolved_now = incidents.update_incident(conn, incident_id, patch)
    if resolved_now:
        alerts.notify_resolved(incident_id)
    return incident
