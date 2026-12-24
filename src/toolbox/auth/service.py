"""The rules of sign-in: users, passwords, sessions, lockout, the first administrator."""
import hashlib
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Optional

from toolbox.auth import passwords
from toolbox.auth import store
from toolbox.auth.store import ROLES, IntegrityError, app_source, connect

logger = logging.getLogger(__name__)

EMAIL_PATTERN = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
# A user name is either an email address or a short plain name (letters, numbers, dot, dash, underscore).
USERNAME_PATTERN = re.compile(r'^[a-z0-9][a-z0-9._-]{2,63}$')
# Names the app uses for itself in logs and job records; nobody can sign in as these.
RESERVED_USERNAMES = frozenset({'canary', 'cli', 'bootstrap', 'system'})
USERNAME_HELP = 'Use an email address, or a user name of 3 to 64 letters, numbers, dots, dashes or underscores.'

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15
# Per client address, across all accounts, so one machine cannot try thousands of emails.
LOGIN_WINDOW_SECONDS = 600
LOGIN_MAX_PER_WINDOW = 30
# A session is renewed while it is used, but never lives longer than this.
ABSOLUTE_SESSION_HOURS = 24 * 7
# Writing last_seen on every request would be a database write per call; once a minute is plenty.
TOUCH_INTERVAL_SECONDS = 60

GENERIC_LOGIN_FAILURE = 'Incorrect user or password, or the account is temporarily locked.'


class AuthError(Exception):
    """A refusal to show the person: `status_code` and a message safe to display."""

    def __init__(self, status_code: int, message: str, code: Optional[str] = None):
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.code = code


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.isoformat()


def _parse(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def session_hours() -> float:
    try:
        return max(0.25, float(os.environ.get('AUTH_SESSION_HOURS', '12')))
    except ValueError:
        return 12.0


def normalize_username(username: str) -> str:
    return (username or '').strip().lower()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def public_user(row: sqlite3.Row | dict) -> dict:
    """The user as the API shows it: never the password hash or the lockout counters."""
    return {
        'id': row['id'],
        'username': row['username'],
        # A row typed in by hand can have a blank name or a role in another case; the app shows the user name
        # instead of nothing, and reads the role without regard to case or stray spaces.
        'name': (row['name'] or '').strip() or row['username'],
        'role': str(row['role'] or '').strip().lower(),
        'is_active': bool(row['is_active']),
        'must_change_password': bool(row['must_change_password']),
        'created_at': row['created_at'],
        'last_login_at': row['last_login_at'],
    }


def log_event(conn: sqlite3.Connection, event: str, username: Optional[str] = None, actor: Optional[str] = None,
              ip: Optional[str] = None, detail: Optional[str] = None) -> None:
    conn.execute(
        'INSERT INTO auth_events (at, event, username, actor, ip, detail, source) VALUES (?, ?, ?, ?, ?, ?, ?)',
        (_iso(_now()), event, username, actor, ip, detail, app_source()),
    )


# ------------------------------------------------------------------ rate limit
_attempts: dict[str, deque] = defaultdict(deque)
_attempts_lock = threading.Lock()


def _check_rate(ip: Optional[str]) -> None:
    if not ip:
        return
    now = time.monotonic()
    with _attempts_lock:
        window = _attempts[ip]
        while window and now - window[0] > LOGIN_WINDOW_SECONDS:
            window.popleft()
        if len(window) >= LOGIN_MAX_PER_WINDOW:
            raise AuthError(429, 'Too many sign-in attempts from this address. Wait a few minutes and try again.')
        window.append(now)


def reset_rate_limits() -> None:
    """For tests."""
    with _attempts_lock:
        _attempts.clear()


# ------------------------------------------------------------------ users
def _validate_username(username: str) -> str:
    username = normalize_username(username)
    if len(username) > 254 or not (EMAIL_PATTERN.match(username) or USERNAME_PATTERN.match(username)):
        raise AuthError(422, USERNAME_HELP)
    if username in RESERVED_USERNAMES:
        raise AuthError(422, 'That user name is reserved. Choose another.')
    return username


def _validate_name_and_role(name: str, role: str) -> str:
    name = (name or '').strip()
    if not name or len(name) > 200:
        raise AuthError(422, 'Enter the person\'s name.')
    if role not in ROLES:
        raise AuthError(422, 'Choose a role: administrator, manager or data analyst.')
    return name


def _validate_identity(username: str, name: str, role: str) -> tuple[str, str]:
    return _validate_username(username), _validate_name_and_role(name, role)


def _require_good_password(password: str, username: str, name: str) -> None:
    problems = passwords.problems_with_new_password(password, username, name)
    if problems:
        raise AuthError(422, ' '.join(problems), code='weak_password')


def create_user(username: str, name: str, role: str, password: Optional[str] = None, must_change_password: bool = True,
                actor: Optional[str] = None) -> tuple[dict, Optional[str]]:
    """Create a user. With no `password` a temporary one is generated; it is returned once and never stored in
    the clear. Returns (user, temporary_password or None)."""
    username, name = _validate_identity(username, name, role)
    temporary = None
    if password is None:
        temporary = password = passwords.generate_temporary_password()
    else:
        _require_good_password(password, username, name)
    now = _iso(_now())
    user_id = uuid.uuid4().hex
    try:
        with connect() as conn:
            conn.execute(
                'INSERT INTO users (id, username, name, role, password_hash, must_change_password, created_at, created_by, '
                'updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                (user_id, username, name, role, passwords.hash_password(password), 1 if must_change_password else 0, now,
                 actor, now),
            )
            log_event(conn, 'user_created', username=username, actor=actor, detail=f'role={role}')
            row = conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
    except IntegrityError:
        raise AuthError(409, 'A user with that name already exists.')
    return public_user(row), temporary


def list_users() -> list[dict]:
    with connect() as conn:
        rows = conn.execute('SELECT * FROM users ORDER BY lower(name)').fetchall()
    return [public_user(row) for row in rows]


def get_user(user_id: str) -> Optional[dict]:
    with connect() as conn:
        row = conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
    return public_user(row) if row else None


def _active_admin_count(conn: sqlite3.Connection, excluding: Optional[str] = None) -> int:
    sql = "SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1"
    args: tuple = ()
    if excluding:
        sql += ' AND id != ?'
        args = (excluding,)
    return conn.execute(sql, args).fetchone()[0]


def update_user(user_id: str, actor: dict, name: Optional[str] = None, role: Optional[str] = None,
                is_active: Optional[bool] = None, username: Optional[str] = None) -> dict:
    """Change a person's name, user name, role or status. A role change or a switch-off ends their sessions."""
    try:
        with connect() as conn:
            row = conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
            if not row:
                raise AuthError(404, 'No such user.')
            new_name = _validate_name_and_role(row['name'] if name is None else name, row['role'] if role is None else role)
            new_role = row['role'] if role is None else role
            new_active = bool(row['is_active']) if is_active is None else bool(is_active)
            # Only a user name that is being changed is checked: an account added by hand keeps working as it is.
            new_username = row['username'] if username is None else _validate_username(username)
            if normalize_username(new_username) == normalize_username(row['username']):
                new_username = row['username']

            removes_admin = row['role'] == 'admin' and bool(row['is_active']) and (new_role != 'admin' or not new_active)
            if removes_admin and _active_admin_count(conn, excluding=user_id) == 0:
                raise AuthError(409, 'There must always be at least one active administrator.')
            if user_id == actor['id'] and not new_active:
                raise AuthError(409, 'You cannot deactivate your own account.')

            conn.execute(
                'UPDATE users SET username = ?, name = ?, role = ?, is_active = ?, updated_at = ? WHERE id = ?',
                (new_username, new_name, new_role, 1 if new_active else 0, _iso(_now()), user_id),
            )
            changes = []
            if new_username != row['username']:
                changes.append(f"user {row['username']} -> {new_username}")
            if new_role != row['role']:
                changes.append(f"role {row['role']} -> {new_role}")
            if new_active != bool(row['is_active']):
                changes.append('activated' if new_active else 'deactivated')
            if new_name != row['name']:
                changes.append('name changed')
            if changes:
                log_event(conn, 'user_updated', username=new_username, actor=actor['username'], detail='; '.join(changes))
            # A role change or a deactivation takes effect at once, not at the next sign-in.
            if new_role != row['role'] or not new_active:
                conn.execute('DELETE FROM auth_sessions WHERE user_id = ?', (user_id,))
            updated = conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
    except IntegrityError:
        raise AuthError(409, 'A user with that name already exists.')
    return public_user(updated)


def admin_reset_password(user_id: str, actor: dict, password: Optional[str] = None) -> tuple[dict, Optional[str]]:
    """Set a new password for someone. The person must change it at their next sign-in, and every session they
    have is ended. Returns (user, temporary_password or None when the administrator chose the password)."""
    temporary = None
    with connect() as conn:
        row = conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
        if not row:
            raise AuthError(404, 'No such user.')
        if password is None:
            temporary = password = passwords.generate_temporary_password()
        else:
            _require_good_password(password, row['username'], row['name'])
        conn.execute(
            'UPDATE users SET password_hash = ?, must_change_password = 1, failed_attempts = 0, locked_until = NULL, '
            'updated_at = ? WHERE id = ?',
            (passwords.hash_password(password), _iso(_now()), user_id),
        )
        conn.execute('DELETE FROM auth_sessions WHERE user_id = ?', (user_id,))
        log_event(conn, 'password_reset', username=row['username'], actor=actor['username'])
        updated = conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
    return public_user(updated), temporary


def change_own_password(user: dict, current_password: str, new_password: str, keep_token: Optional[str] = None) -> dict:
    with connect() as conn:
        row = conn.execute('SELECT * FROM users WHERE id = ?', (user['id'],)).fetchone()
        if not row or not passwords.verify_password(current_password or '', row['password_hash']):
            raise AuthError(403, 'The current password is not correct.')
        if current_password == new_password:
            raise AuthError(422, 'Choose a password you have not used just now.')
        _require_good_password(new_password, row['username'], row['name'])
        conn.execute(
            'UPDATE users SET password_hash = ?, must_change_password = 0, updated_at = ? WHERE id = ?',
            (passwords.hash_password(new_password), _iso(_now()), user['id']),
        )
        # Every other device is signed out; this one stays.
        if keep_token:
            conn.execute('DELETE FROM auth_sessions WHERE user_id = ? AND token_hash != ?', (user['id'], _hash_token(keep_token)))
        else:
            conn.execute('DELETE FROM auth_sessions WHERE user_id = ?', (user['id'],))
        log_event(conn, 'password_changed', username=row['username'], actor=row['username'])
        updated = conn.execute('SELECT * FROM users WHERE id = ?', (user['id'],)).fetchone()
    return public_user(updated)


# ------------------------------------------------------------------ sessions
def authenticate(username: str, password: str, ip: Optional[str] = None, user_agent: Optional[str] = None) -> tuple[str, str, dict]:
    """Check the credentials and start a session. Returns (token, expires_at, user).

    Every failure gives the same message, so the answer never says which part was wrong or whether the account
    exists. After MAX_FAILED_ATTEMPTS wrong passwords the account is locked for LOCKOUT_MINUTES."""
    _check_rate(ip)
    username = normalize_username(username)
    if not username or not password or len(password) > passwords.MAX_LENGTH * 4:
        passwords.waste_time()
        raise AuthError(401, GENERIC_LOGIN_FAILURE)

    failure: Optional[AuthError] = None
    # A failed attempt must be WRITTEN (the failure count, the lock, the audit line), so the refusal is raised
    # only after this block has committed; raising inside it would roll all of that back.
    with connect() as conn:
        row = conn.execute('SELECT * FROM users WHERE lower(username) = ?', (username,)).fetchone()
        locked_until = _parse(row['locked_until']) if row is not None else None
        if row is None:
            passwords.waste_time()
            log_event(conn, 'login_failed', username=username, ip=ip, detail='unknown user')
            failure = AuthError(401, GENERIC_LOGIN_FAILURE)
        elif locked_until and locked_until > _now():
            passwords.waste_time()
            log_event(conn, 'login_blocked', username=username, ip=ip, detail='account locked')
            failure = AuthError(401, GENERIC_LOGIN_FAILURE)
        elif not passwords.verify_password(password, row['password_hash']) or not row['is_active']:
            attempts = row['failed_attempts'] + 1
            lock = None
            if attempts >= MAX_FAILED_ATTEMPTS:
                lock = _iso(_now() + timedelta(minutes=LOCKOUT_MINUTES))
                attempts = 0
            conn.execute('UPDATE users SET failed_attempts = ?, locked_until = ? WHERE id = ?', (attempts, lock, row['id']))
            log_event(conn, 'login_failed', username=username, ip=ip,
                      detail='account locked' if lock else ('inactive' if not row['is_active'] else 'wrong password'))
            failure = AuthError(401, GENERIC_LOGIN_FAILURE)
        else:
            new_hash = passwords.hash_password(password) if passwords.needs_rehash(row['password_hash']) else row['password_hash']
            now = _now()
            token = secrets.token_urlsafe(32)
            expires = now + timedelta(hours=session_hours())
            conn.execute(
                'UPDATE users SET failed_attempts = 0, locked_until = NULL, last_login_at = ?, password_hash = ? WHERE id = ?',
                (_iso(now), new_hash, row['id']),
            )
            conn.execute(
                'INSERT INTO auth_sessions (token_hash, user_id, created_at, last_seen_at, expires_at, ip, user_agent, source) '
                'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                (_hash_token(token), row['id'], _iso(now), _iso(now), _iso(expires), ip, (user_agent or '')[:300], app_source()),
            )
            conn.execute('DELETE FROM auth_sessions WHERE expires_at < ?', (_iso(now),))
            log_event(conn, 'login', username=username, ip=ip)
            updated = conn.execute('SELECT * FROM users WHERE id = ?', (row['id'],)).fetchone()
    if failure is not None:
        raise failure
    return token, _iso(expires), public_user(updated)


def resolve_session(token: str) -> Optional[dict]:
    """The user a session token belongs to, or None (unknown, expired, or the account is off). A valid token
    renews the session, up to ABSOLUTE_SESSION_HOURS from when it began."""
    if not token or len(token) > 200:
        return None
    token_hash = _hash_token(token)
    now = _now()
    with connect() as conn:
        row = conn.execute(
            'SELECT s.created_at AS s_created, s.last_seen_at AS s_seen, s.expires_at AS s_expires, u.* '
            'FROM auth_sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ? AND s.source = ?',
            (token_hash, app_source()),
        ).fetchone()
        if row is None:
            return None
        expires = _parse(row['s_expires'])
        created = _parse(row['s_created'])
        if not row['is_active'] or expires is None or expires <= now or created is None \
                or now - created > timedelta(hours=ABSOLUTE_SESSION_HOURS):
            conn.execute('DELETE FROM auth_sessions WHERE token_hash = ?', (token_hash,))
            return None
        seen = _parse(row['s_seen']) or created
        if (now - seen).total_seconds() >= TOUCH_INTERVAL_SECONDS:
            new_expiry = min(now + timedelta(hours=session_hours()), created + timedelta(hours=ABSOLUTE_SESSION_HOURS))
            conn.execute('UPDATE auth_sessions SET last_seen_at = ?, expires_at = ? WHERE token_hash = ?',
                         (_iso(now), _iso(new_expiry), token_hash))
    return public_user(row)


def end_session(token: str) -> None:
    if not token:
        return
    with connect() as conn:
        conn.execute('DELETE FROM auth_sessions WHERE token_hash = ?', (_hash_token(token),))


def recent_events(limit: int = 100) -> list[dict]:
    with connect() as conn:
        rows = conn.execute('SELECT at, event, username, actor, ip, detail FROM auth_events WHERE source = ? '
                            'ORDER BY id DESC LIMIT ?', (app_source(), limit)).fetchall()
    return [dict(row) for row in rows]


# ------------------------------------------------------------------ first start
def bootstrap() -> None:
    """Make sure someone can sign in. Runs at start-up and never overwrites an existing user.

    1. Say where the accounts are kept (the shared Postgres table, or a local SQLite file).
    2. With the SQLite back end only: if AUTH_SEED_DB points at another auth.sqlite3, copy its users at every start,
       so a second copy of the app can use the first one's accounts. With Postgres both copies read the same table,
       so there is nothing to copy.
    3. If there are still no users and ADMIN_USERNAME (or the older ADMIN_EMAIL) and ADMIN_PASSWORD are set, create
       that administrator, who must change the password at first sign-in.
    4. Otherwise say how to create one. The app still starts, but nobody can sign in until then.
    """
    try:
        logger.warning('auth: accounts are kept in %s', store.describe())
        _seed_from_other_db()
        with connect() as conn:
            count = conn.execute('SELECT COUNT(*) FROM users').fetchone()[0]
        if count:
            logger.warning('auth: %d account(s) found; no first administrator is created.', count)
            return
        username = normalize_username(os.environ.get('ADMIN_USERNAME') or os.environ.get('ADMIN_EMAIL', ''))
        password = os.environ.get('ADMIN_PASSWORD', '')
        if username and password:
            create_user(username, os.environ.get('ADMIN_NAME', '').strip() or 'Administrator', 'admin', password,
                        must_change_password=True, actor='bootstrap')
            logger.warning('auth: created the first administrator %s from ADMIN_USERNAME; they must change the password '
                           'at first sign-in. Remove ADMIN_PASSWORD from the environment now.', username)
        else:
            logger.warning('auth: there are no users, so nobody can sign in. Set ADMIN_USERNAME and ADMIN_PASSWORD for the '
                           'first start, or run:  python -m toolbox.auth.cli create-user --role admin')
    except Exception:
        # Never stop the app from starting over this; the cause is in the log.
        logger.exception('auth: start-up check failed')


def _seed_from_other_db() -> bool:
    source = os.environ.get('AUTH_SEED_DB', '').strip()
    if not source:
        return False
    if store.backend() != 'sqlite':
        logger.warning('auth: AUTH_SEED_DB is ignored: accounts are in the shared database, so there is nothing to copy.')
        return False
    if not os.path.exists(source):
        logger.warning('auth: AUTH_SEED_DB=%s does not exist; not copying users', source)
        return False
    copied = copy_users_from(source)
    logger.warning('auth: copied %d user(s) from %s', copied, source)
    return copied > 0


def _with_username(row: sqlite3.Row) -> dict:
    """A users row as a dict with a 'username' key, also when it comes from a database made before the column was
    renamed from 'email'."""
    data = dict(row)
    if 'username' not in data and 'email' in data:
        data['username'] = data['email']
    return data


def copy_users_from(source_path: str) -> int:
    """Copy users (and only users) from another auth database, adding new ones and updating existing ones by
    user name. Used by the sandbox so the same accounts work there."""
    src = sqlite3.connect(f'file:{source_path}?mode=ro', uri=True, timeout=5)
    src.row_factory = sqlite3.Row
    try:
        rows = src.execute('SELECT * FROM users').fetchall()
    finally:
        src.close()
    copied = 0
    with connect() as conn:
        for row in rows:
            row = _with_username(row)
            existing = conn.execute('SELECT id, role, password_hash, is_active FROM users WHERE username = ?',
                                    (row['username'],)).fetchone()
            if existing and (existing['role'] != row['role'] or existing['password_hash'] != row['password_hash']
                             or existing['is_active'] != row['is_active']):
                conn.execute('DELETE FROM auth_sessions WHERE user_id = ?', (existing['id'],))
            conn.execute(
                'INSERT INTO users (id, username, name, role, password_hash, is_active, must_change_password, created_at, '
                'created_by, updated_at, last_login_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) '
                'ON CONFLICT(username) DO UPDATE SET name = excluded.name, role = excluded.role, '
                'password_hash = excluded.password_hash, is_active = excluded.is_active, '
                'must_change_password = excluded.must_change_password, updated_at = excluded.updated_at',
                (row['id'], row['username'], row['name'], row['role'], row['password_hash'], row['is_active'],
                 row['must_change_password'], row['created_at'], row['created_by'], row['updated_at'], row['last_login_at']),
            )
            copied += 1
        log_event(conn, 'users_copied', actor='bootstrap', detail=f'{copied} from {os.path.basename(source_path)}')
    return copied
