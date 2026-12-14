-- SDA Toolbox sign-in tables for Postgres. Safe to run more than once.
--
-- The app creates anything missing when it starts, if its database user is allowed to. Run this yourself (as a
-- user who may create tables) when the app's user may not, or to check what it will create.
--
--   users          the accounts: who can sign in, with what role. If you made this table by hand, this script
--                  leaves it alone (CREATE TABLE IF NOT EXISTS) and only adds the unique index on username.
--   auth_sessions  one row per signed-in browser. Only a hash of the token is kept.
--   auth_events    the sign-in activity log shown on Admin > Users. No passwords.
--   tickets, ticket_events   what people report and the conversation about it.
--
-- Passwords in users.password_hash must be in the app's own format (scrypt$...), never plain text. To set or
-- reset one without ever typing it into SQL, run:
--   python -m toolbox.auth.cli reset-password --username <the user>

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
);

CREATE TABLE IF NOT EXISTS auth_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    ip TEXT,
    user_agent TEXT,
    source TEXT NOT NULL DEFAULT 'live'
);

CREATE TABLE IF NOT EXISTS auth_events (
    id BIGSERIAL PRIMARY KEY,
    at TEXT NOT NULL, event TEXT NOT NULL, username TEXT, actor TEXT, ip TEXT, detail TEXT,
    source TEXT NOT NULL DEFAULT 'live'
);

CREATE INDEX IF NOT EXISTS idx_auth_sessions_user ON auth_sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_auth_sessions_expires ON auth_sessions(expires_at);
CREATE INDEX IF NOT EXISTS idx_auth_events_at ON auth_events(at);
CREATE UNIQUE INDEX IF NOT EXISTS users_username_key ON users (username);

-- Tickets (Report a problem, My tickets, Admin > Tickets).
CREATE TABLE IF NOT EXISTS tickets (
    id BIGSERIAL PRIMARY KEY,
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
);

-- A tickets table made before the Asana link existed gets the two columns here.
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS asana_gid TEXT;
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS asana_url TEXT;

CREATE TABLE IF NOT EXISTS ticket_events (
    id BIGSERIAL PRIMARY KEY,
    ticket_id BIGINT NOT NULL,
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    actor TEXT NOT NULL DEFAULT '',
    actor_name TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    internal INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_tickets_requester ON tickets(requester);
CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status);
CREATE INDEX IF NOT EXISTS idx_ticket_events_ticket ON ticket_events(ticket_id);

-- If the app connects as a user that may only read and write (not create), give it what it needs:
--   GRANT SELECT, INSERT, UPDATE, DELETE ON users, auth_sessions, auth_events, tickets, ticket_events TO <app_user>;
--   GRANT USAGE, SELECT ON SEQUENCE auth_events_id_seq, tickets_id_seq, ticket_events_id_seq TO <app_user>;
