-- SDA Toolbox job history, incidents, alert log and UUID reservations, for Postgres. Safe to run more than once.
--
-- These four tables live today in two SQLite files on the app's data volume (jobs.sqlite3 and uuid_cache.db). This is
-- the schema they move to, so the history survives a redeploy on a platform without persistent volumes. Run it on the
-- same database as scripts/auth_postgres.sql (users, sessions, tickets).
--
--   jobs          one row per tool run: what ran, how it ended, and why it failed. Feeds the Dashboard counts, the
--                 Reliability page (success rate, MTTR) and the failure analysis.
--   incidents     repeated failures of a tool, tracked as one episode from open to resolved.
--   alerts_sent   every alert the notifier sent; its repeat windows (A1-A7) are read back from here.
--   uuid_reserve  the register of UUIDs the UUID tools have reserved, so none is reported available twice. Losing it
--                 changes the checker's answers, so it is kept, not treated as a cache.
--
-- Timestamps are TEXT in UTC ISO 8601 ('2026-12-16T09:41:07.512344+00:00'), as in the sign-in tables, because the
-- code compares and sorts them as text; uuid_reserve.created_at uses SQLite's own 'YYYY-MM-DD HH:MM:SS' form.
-- `env` is 'live' for the live app and 'sandbox' for the sandbox, so a sandbox pointed at this database by mistake
-- can never be counted in the live success rate (the code filters on it).

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    tool TEXT NOT NULL,
    label TEXT NOT NULL,
    method TEXT NOT NULL,
    path TEXT NOT NULL,
    status TEXT NOT NULL,                      -- active | completed | failed
    status_code INTEGER,
    client_host TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    duration_ms INTEGER,
    error TEXT,
    error_category TEXT,                       -- user_input | resource | dependency | interrupted | code_error ...
    error_type TEXT,
    error_detail TEXT,
    traceback_hash TEXT,
    stage TEXT,
    source TEXT NOT NULL DEFAULT 'user',       -- user | canary
    input_bytes BIGINT,
    data_warning TEXT,
    client_job_id TEXT,
    username TEXT,
    env TEXT NOT NULL DEFAULT 'live',
    instance_id TEXT                            -- the app process that started it (job_instances.id)
);
-- For a jobs table made before instance tracking:
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS instance_id TEXT;

CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_jobs_started_at ON jobs(started_at);
CREATE INDEX IF NOT EXISTS idx_jobs_tool_started ON jobs(tool, started_at);
CREATE INDEX IF NOT EXISTS idx_jobs_category ON jobs(error_category);
CREATE INDEX IF NOT EXISTS idx_jobs_client_job_id ON jobs(client_job_id);
CREATE INDEX IF NOT EXISTS idx_jobs_env_started ON jobs(env, started_at);
CREATE INDEX IF NOT EXISTS idx_jobs_active_instance ON jobs(env, instance_id) WHERE status = 'active';

CREATE TABLE IF NOT EXISTS incidents (
    id TEXT PRIMARY KEY,
    tool TEXT NOT NULL,
    title TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'sev3',     -- sev1 | sev2 | sev3
    status TEXT NOT NULL DEFAULT 'open',       -- open | acknowledged | resolved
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
    last_job_id TEXT,
    env TEXT NOT NULL DEFAULT 'live'
);

CREATE INDEX IF NOT EXISTS idx_incidents_status ON incidents(status);
CREATE INDEX IF NOT EXISTS idx_incidents_env_status ON incidents(env, status);

CREATE TABLE IF NOT EXISTS alerts_sent (
    id BIGSERIAL PRIMARY KEY,
    rule TEXT NOT NULL,                        -- A1 .. A7, RESOLVED
    tool TEXT NOT NULL DEFAULT '',
    key TEXT NOT NULL DEFAULT '',
    severity TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    channels TEXT NOT NULL DEFAULT '',
    summary TEXT,
    env TEXT NOT NULL DEFAULT 'live'
);

CREATE INDEX IF NOT EXISTS idx_alerts_sent_lookup ON alerts_sent(rule, tool, key, sent_at);

CREATE TABLE IF NOT EXISTS uuid_reserve (
    env TEXT NOT NULL DEFAULT 'live',
    uuid TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
    PRIMARY KEY (env, uuid)
);

-- One row per running app process, refreshed every 30 s. When several copies of the app share this database (two
-- replicas, or the old and the new one during a redeploy), a job left 'active' is only marked interrupted once the
-- process that started it has stopped refreshing its row, so one copy's start-up never ends another copy's runs.
CREATE TABLE IF NOT EXISTS job_instances (
    id TEXT PRIMARY KEY,
    env TEXT NOT NULL DEFAULT 'live',
    started_at TEXT NOT NULL,
    last_seen TEXT NOT NULL
);

-- If the app connects as a user that may only read and write (not create), give it what it needs:
--   GRANT SELECT, INSERT, UPDATE, DELETE ON jobs, incidents, alerts_sent, uuid_reserve, job_instances TO <app_user>;
--   GRANT USAGE, SELECT ON SEQUENCE alerts_sent_id_seq TO <app_user>;
