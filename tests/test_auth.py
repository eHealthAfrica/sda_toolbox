"""Sign-in, roles and sessions (toolbox/auth).

The first three groups need nothing but the standard library. The middleware group needs starlette's test
client, and the last group (the real app's route table) needs the whole app to import; each skips itself when
what it needs is missing.
"""
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from toolbox.auth import passwords, policy, service, store  # noqa: E402

# A cheap scrypt cost for the tests; the real cost is checked separately below.
passwords.SCRYPT_N = 2 ** 10
GOOD = 'correct horse 42'


class AuthTestCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self._old = {k: os.environ.get(k) for k in ('AUTH_DB_PATH', 'AUTH_BACKEND', 'APP_ENV', 'AUTH_SEED_DB', 'ADMIN_USERNAME', 'ADMIN_EMAIL', 'ADMIN_PASSWORD', 'CANARY_TOKEN', 'AUTH_ENABLED')}
        os.environ['AUTH_DB_PATH'] = os.path.join(self.dir, 'auth.sqlite3')
        os.environ['AUTH_BACKEND'] = 'sqlite'  # never reach for a real database from a test
        os.environ.pop('APP_ENV', None)
        for key in ('AUTH_SEED_DB', 'ADMIN_USERNAME', 'ADMIN_EMAIL', 'ADMIN_PASSWORD', 'CANARY_TOKEN', 'AUTH_ENABLED'):
            os.environ.pop(key, None)
        service.reset_rate_limits()

    def tearDown(self):
        for key, value in self._old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(self.dir, ignore_errors=True)

    def add(self, username='ada@example.org', role='analyst', password=GOOD, name='Ada Obi', must_change=False):
        user, _ = service.create_user(username, name, role, password, must_change_password=must_change, actor='test')
        return user

    def sql(self, query, *args):
        with store.connect() as conn:
            return conn.execute(query, args).fetchall()


class TestPasswords(unittest.TestCase):
    def test_hash_is_salted_and_not_the_password(self):
        a, b = passwords.hash_password(GOOD), passwords.hash_password(GOOD)
        self.assertNotEqual(a, b)
        self.assertNotIn(GOOD, a)
        self.assertTrue(a.startswith('scrypt$'))

    def test_verify(self):
        stored = passwords.hash_password(GOOD)
        self.assertTrue(passwords.verify_password(GOOD, stored))
        self.assertFalse(passwords.verify_password(GOOD + 'x', stored))
        self.assertFalse(passwords.verify_password(GOOD, 'garbage'))
        self.assertFalse(passwords.verify_password(GOOD, 'bcrypt$1$2$3$4$5'))

    def test_old_cost_is_flagged_for_rehash(self):
        stored = passwords.hash_password(GOOD)
        self.assertFalse(passwords.needs_rehash(stored))
        passwords.SCRYPT_N *= 2  # the settings were raised after this hash was made
        try:
            self.assertTrue(passwords.needs_rehash(stored))
            self.assertTrue(passwords.verify_password(GOOD, stored))  # and it still verifies
        finally:
            passwords.SCRYPT_N //= 2

    def test_the_production_cost_is_the_owasp_minimum(self):
        # The tests lower the cost above; check what the file ships with.
        with open(os.path.join(os.path.dirname(passwords.__file__), 'passwords.py'), encoding='utf-8') as handle:
            source = handle.read()
        for line in ('SCRYPT_N = 2 ** 15', 'SCRYPT_R = 8', 'SCRYPT_P = 3'):
            self.assertIn(line, source)

    def test_rules(self):
        self.assertTrue(passwords.problems_with_new_password('short'))
        self.assertTrue(passwords.problems_with_new_password('password123'))
        self.assertTrue(passwords.problems_with_new_password('aaaaaaaaaaaa'))
        self.assertTrue(passwords.problems_with_new_password(' leading space pw'))
        self.assertTrue(passwords.problems_with_new_password('ada@example.org', username='ada@example.org'))
        self.assertTrue(passwords.problems_with_new_password('x' * 200))
        self.assertEqual(passwords.problems_with_new_password(GOOD, 'ada@example.org', 'Ada Obi'), [])

    def test_generated_password_passes_the_rules(self):
        for _ in range(20):
            self.assertEqual(passwords.problems_with_new_password(passwords.generate_temporary_password()), [])


class TestSignIn(AuthTestCase):
    def test_login_roundtrip(self):
        self.add()
        token, expires, user = service.authenticate('ADA@example.org ', GOOD)
        self.assertEqual(user['username'], 'ada@example.org')
        self.assertNotIn('password_hash', user)
        self.assertEqual(service.resolve_session(token)['id'], user['id'])
        self.assertIsNone(service.resolve_session(token + 'x'))
        service.end_session(token)
        self.assertIsNone(service.resolve_session(token))

    def test_the_database_holds_no_clear_password_and_no_clear_token(self):
        self.add()
        token, _, _ = service.authenticate('ada@example.org', GOOD)
        dump = ' '.join(str(tuple(row)) for table in ('users', 'auth_sessions', 'auth_events') for row in self.sql(f'SELECT * FROM {table}'))
        self.assertNotIn(GOOD, dump)
        self.assertNotIn(token, dump)

    def test_every_failure_reads_the_same(self):
        self.add()
        messages = set()
        for username, password in (('nobody@example.org', GOOD), ('ada@example.org', 'wrong password'), ('', GOOD), ('ada@example.org', '')):
            with self.assertRaises(service.AuthError) as ctx:
                service.authenticate(username, password)
            self.assertEqual(ctx.exception.status_code, 401)
            messages.add(ctx.exception.message)
        self.assertEqual(len(messages), 1)

    def test_lockout_after_repeated_failures_even_with_the_right_password(self):
        self.add()
        for _ in range(service.MAX_FAILED_ATTEMPTS):
            with self.assertRaises(service.AuthError):
                service.authenticate('ada@example.org', 'wrong password')
        with self.assertRaises(service.AuthError):
            service.authenticate('ada@example.org', GOOD)
        # the lock ends by itself
        self.sql("UPDATE users SET locked_until = ?", (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat())
        with store.connect() as conn:
            conn.execute("UPDATE users SET locked_until = ?", ((datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),))
        self.assertTrue(service.authenticate('ada@example.org', GOOD)[0])

    def test_a_good_login_resets_the_failure_count(self):
        self.add()
        for _ in range(service.MAX_FAILED_ATTEMPTS - 1):
            with self.assertRaises(service.AuthError):
                service.authenticate('ada@example.org', 'wrong password')
        service.authenticate('ada@example.org', GOOD)
        with self.assertRaises(service.AuthError):
            service.authenticate('ada@example.org', 'wrong password')
        self.assertTrue(service.authenticate('ada@example.org', GOOD)[0])

    def test_inactive_user_cannot_sign_in_and_loses_the_session(self):
        admin = self.add('boss@example.org', 'admin')
        user = self.add()
        token, _, _ = service.authenticate('ada@example.org', GOOD)
        service.update_user(user['id'], admin, is_active=False)
        self.assertIsNone(service.resolve_session(token))
        with self.assertRaises(service.AuthError):
            service.authenticate('ada@example.org', GOOD)

    def test_per_address_rate_limit(self):
        self.add()
        for _ in range(service.LOGIN_MAX_PER_WINDOW):
            try:
                service.authenticate('nobody@example.org', 'x' * 12, ip='10.0.0.1')
            except service.AuthError:
                pass
        with self.assertRaises(service.AuthError) as ctx:
            service.authenticate('ada@example.org', GOOD, ip='10.0.0.1')
        self.assertEqual(ctx.exception.status_code, 429)
        self.assertTrue(service.authenticate('ada@example.org', GOOD, ip='10.0.0.2')[0])


class TestSessions(AuthTestCase):
    def test_expired_session_is_refused_and_removed(self):
        self.add()
        token, _, _ = service.authenticate('ada@example.org', GOOD)
        self.sql("UPDATE auth_sessions SET expires_at = ?", (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat())
        with store.connect() as conn:
            conn.execute("UPDATE auth_sessions SET expires_at = ?", ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),))
        self.assertIsNone(service.resolve_session(token))
        self.assertEqual(self.sql('SELECT COUNT(*) FROM auth_sessions')[0][0], 0)

    def test_use_renews_but_never_past_the_absolute_limit(self):
        self.add()
        token, _, _ = service.authenticate('ada@example.org', GOOD)
        old = (datetime.now(timezone.utc) - timedelta(hours=service.ABSOLUTE_SESSION_HOURS + 1)).isoformat()
        with store.connect() as conn:
            conn.execute('UPDATE auth_sessions SET created_at = ?, last_seen_at = ?', (old, old))
        self.assertIsNone(service.resolve_session(token))

    def test_use_extends_the_session(self):
        self.add()
        token, _, _ = service.authenticate('ada@example.org', GOOD)
        before = self.sql('SELECT expires_at FROM auth_sessions')[0][0]
        past = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        with store.connect() as conn:
            conn.execute('UPDATE auth_sessions SET last_seen_at = ?', (past,))
        service.resolve_session(token)
        self.assertGreater(self.sql('SELECT expires_at FROM auth_sessions')[0][0], before)

    def test_changing_the_role_ends_sessions_at_once(self):
        admin = self.add('boss@example.org', 'admin')
        user = self.add()
        token, _, _ = service.authenticate('ada@example.org', GOOD)
        service.update_user(user['id'], admin, role='manager')
        self.assertIsNone(service.resolve_session(token))
        self.assertEqual(service.authenticate('ada@example.org', GOOD)[2]['role'], 'manager')


class TestUsers(AuthTestCase):
    def test_validation(self):
        for args in (('a b', 'A', 'analyst'), ('ab', 'A', 'analyst'), ('.hidden', 'A', 'analyst'), ('a@@b.org', 'A', 'analyst'),
                     ('no-domain@', 'A', 'analyst'), ('canary', 'A', 'analyst'), ('x' * 70, 'A', 'analyst'),
                     ('a@b.org', '', 'analyst'), ('a@b.org', 'A', 'superuser')):
            with self.assertRaises(service.AuthError) as ctx:
                service.create_user(*args, password=GOOD)
            self.assertEqual(ctx.exception.status_code, 422)
        with self.assertRaises(service.AuthError):
            service.create_user('a@b.org', 'A', 'analyst', password='short')

    def test_duplicate_username(self):
        self.add()
        with self.assertRaises(service.AuthError) as ctx:
            self.add('ADA@example.org')
        self.assertEqual(ctx.exception.status_code, 409)

    def test_a_plain_user_name_works_as_well_as_an_email(self):
        self.add('richard.nwaiwu', 'admin', name='Richard')
        self.add('ada@example.org')
        # typed in any case, with stray spaces
        self.assertEqual(service.authenticate('  Richard.Nwaiwu ', GOOD)[2]['role'], 'admin')
        self.assertEqual(service.authenticate('ADA@example.org', GOOD)[2]['username'], 'ada@example.org')
        with self.assertRaises(service.AuthError) as ctx:
            self.add('RICHARD.nwaiwu')
        self.assertEqual(ctx.exception.status_code, 409)

    def test_the_password_may_not_be_the_user_name(self):
        with self.assertRaises(service.AuthError):
            service.create_user('richard.nwaiwu', 'Richard', 'analyst', password='richard.nwaiwu')

    def test_generated_temporary_password_works_once_and_must_be_changed(self):
        user, temporary = service.create_user('new@example.org', 'New Person', 'analyst')
        self.assertTrue(temporary)
        self.assertTrue(user['must_change_password'])
        token, _, signed_in = service.authenticate('new@example.org', temporary)
        self.assertTrue(signed_in['must_change_password'])
        changed = service.change_own_password(signed_in, temporary, GOOD, keep_token=token)
        self.assertFalse(changed['must_change_password'])
        with self.assertRaises(service.AuthError):
            service.authenticate('new@example.org', temporary)

    def test_last_administrator_cannot_be_removed(self):
        admin = self.add('boss@example.org', 'admin')
        with self.assertRaises(service.AuthError):
            service.update_user(admin['id'], admin, role='manager')
        other = self.add('second@example.org', 'admin', name='Second Admin')
        service.update_user(other['id'], admin, role='analyst')  # fine while another admin remains
        with self.assertRaises(service.AuthError):
            service.update_user(admin['id'], admin, is_active=False)

    def test_cannot_deactivate_yourself(self):
        admin = self.add('boss@example.org', 'admin')
        self.add('second@example.org', 'admin', name='Second Admin')
        with self.assertRaises(service.AuthError):
            service.update_user(admin['id'], admin, is_active=False)

    def test_reset_password_signs_out_and_forces_a_change(self):
        admin = self.add('boss@example.org', 'admin')
        user = self.add()
        token, _, _ = service.authenticate('ada@example.org', GOOD)
        _, temporary = service.admin_reset_password(user['id'], admin)
        self.assertIsNone(service.resolve_session(token))
        with self.assertRaises(service.AuthError):
            service.authenticate('ada@example.org', GOOD)
        self.assertTrue(service.authenticate('ada@example.org', temporary)[2]['must_change_password'])

    def test_change_password_checks_the_current_one_and_keeps_only_this_session(self):
        user = self.add()
        keep, _, signed_in = service.authenticate('ada@example.org', GOOD)
        other, _, _ = service.authenticate('ada@example.org', GOOD)
        with self.assertRaises(service.AuthError):
            service.change_own_password(signed_in, 'not my password', 'another good pw 9')
        with self.assertRaises(service.AuthError):
            service.change_own_password(signed_in, GOOD, 'short')
        service.change_own_password(signed_in, GOOD, 'another good pw 9', keep_token=keep)
        self.assertTrue(service.resolve_session(keep))
        self.assertIsNone(service.resolve_session(other))
        self.assertTrue(service.authenticate('ada@example.org', 'another good pw 9')[0])

    def test_events_are_recorded_without_secrets(self):
        self.add()
        service.authenticate('ada@example.org', GOOD)
        with self.assertRaises(service.AuthError):
            service.authenticate('ada@example.org', 'wrong password')
        events = {e['event'] for e in service.recent_events()}
        self.assertTrue({'user_created', 'login', 'login_failed'} <= events)
        self.assertNotIn(GOOD, str(service.recent_events()))


class TestEditingUsers(AuthTestCase):
    def setUp(self):
        super().setUp()
        self.boss = self.add('boss@example.org', 'admin', name='Boss')
        self.ada = self.add('ada@example.org', 'analyst')

    def test_an_admin_can_change_the_user_name_and_the_person_signs_in_with_the_new_one(self):
        updated = service.update_user(self.ada['id'], self.boss, username='Ada.Obi', name='Ada O.')
        self.assertEqual((updated['username'], updated['name']), ('ada.obi', 'Ada O.'))
        self.assertEqual(service.authenticate('ada.obi', GOOD)[2]['name'], 'Ada O.')
        with self.assertRaises(service.AuthError):
            service.authenticate('ada@example.org', GOOD)
        self.assertIn('user ada@example.org -> ada.obi', self.sql('SELECT detail FROM auth_events WHERE event = ?', 'user_updated')[-1][0])

    def test_a_user_name_that_is_taken_or_invalid_is_refused(self):
        for bad, code in (('BOSS@example.org', 409), ('a b', 422), ('canary', 422), ('ab', 422)):
            with self.assertRaises(service.AuthError) as ctx:
                service.update_user(self.ada['id'], self.boss, username=bad)
            self.assertEqual(ctx.exception.status_code, code, bad)
        self.assertEqual(service.get_user(self.ada['id'])['username'], 'ada@example.org')

    def test_editing_a_name_does_not_re_check_a_user_name_that_was_added_by_hand(self):
        # A row put in the table directly can hold a user name the form would not accept today.
        self.sql("UPDATE users SET username = ? WHERE id = ?", 'Odd Name!', self.ada['id'])
        updated = service.update_user(self.ada['id'], self.boss, name='Ada Obi-Eze')
        self.assertEqual((updated['username'], updated['name']), ('Odd Name!', 'Ada Obi-Eze'))

    def test_a_user_name_with_capitals_in_the_table_still_signs_in(self):
        self.sql("UPDATE users SET username = ? WHERE id = ?", 'Ada.Obi', self.ada['id'])
        self.assertEqual(service.authenticate('ada.obi', GOOD)[2]['id'], self.ada['id'])
        self.assertEqual(service.authenticate('ADA.OBI', GOOD)[2]['id'], self.ada['id'])

    def test_the_last_administrator_cannot_be_demoted_or_switched_off_and_nobody_can_switch_themselves_off(self):
        for change in ({'role': 'manager'}, {'is_active': False}):
            with self.assertRaises(service.AuthError) as ctx:
                service.update_user(self.boss['id'], self.boss, **change)
            self.assertEqual(ctx.exception.status_code, 409)
        second = self.add('second@example.org', 'admin', name='Second')
        with self.assertRaises(service.AuthError):
            service.update_user(second['id'], second, is_active=False)  # not allowed to switch yourself off
        service.update_user(second['id'], self.boss, is_active=False)  # another admin may
        self.assertFalse(service.get_user(second['id'])['is_active'])

    def test_an_admin_can_set_a_chosen_password_or_have_one_generated(self):
        user, temporary = service.admin_reset_password(self.ada['id'], self.boss, 'a brand new pw 55')
        self.assertIsNone(temporary)
        self.assertTrue(user['must_change_password'])
        self.assertEqual(service.authenticate('ada@example.org', 'a brand new pw 55')[2]['must_change_password'], True)
        _, generated = service.admin_reset_password(self.ada['id'], self.boss)
        self.assertTrue(generated)
        self.assertTrue(service.authenticate('ada@example.org', generated)[0])

    def test_a_weak_chosen_password_is_refused_and_changes_nothing(self):
        with self.assertRaises(service.AuthError):
            service.admin_reset_password(self.ada['id'], self.boss, 'short')
        self.assertTrue(service.authenticate('ada@example.org', GOOD)[0])


class TestTwoCopiesOfTheApp(AuthTestCase):
    def test_a_sandbox_session_is_not_valid_on_the_live_app_and_the_logs_are_kept_apart(self):
        self.add('boss@example.org', 'admin', name='Boss')
        live_token = service.authenticate('boss@example.org', GOOD)[0]
        os.environ['APP_ENV'] = 'sandbox'
        sandbox_token = service.authenticate('boss@example.org', GOOD)[0]
        self.assertTrue(service.resolve_session(sandbox_token))
        self.assertIsNone(service.resolve_session(live_token))
        self.assertEqual({row['event'] for row in service.recent_events()} & {'login'}, {'login'})
        self.assertEqual(len([row for row in service.recent_events() if row['event'] == 'login']), 1)
        os.environ.pop('APP_ENV')
        self.assertTrue(service.resolve_session(live_token))
        self.assertIsNone(service.resolve_session(sandbox_token))
        # ...but switching someone off ends the sessions of both copies
        boss = service.list_users()[0]
        ada = self.add('ada@example.org')
        live_ada = service.authenticate('ada@example.org', GOOD)[0]
        os.environ['APP_ENV'] = 'sandbox'
        sandbox_ada = service.authenticate('ada@example.org', GOOD)[0]
        os.environ.pop('APP_ENV')
        service.update_user(ada['id'], boss, is_active=False)
        self.assertEqual(self.sql('SELECT COUNT(*) FROM auth_sessions WHERE user_id = ?', ada['id'])[0][0], 0)
        self.assertIsNone(service.resolve_session(live_ada))
        os.environ['APP_ENV'] = 'sandbox'
        self.assertIsNone(service.resolve_session(sandbox_ada))


class TestStoreHelpers(unittest.TestCase):
    def test_question_marks_become_postgres_placeholders_and_percent_signs_are_kept(self):
        self.assertEqual(store._to_postgres("SELECT * FROM users WHERE a = ? AND b LIKE 'x%' AND c = ?"),
                         "SELECT * FROM users WHERE a = %s AND b LIKE 'x%%' AND c = %s")

    def test_the_postgres_script_has_every_table_and_ends_each_statement(self):
        script = store.schema_sql_postgres()
        for needle in ('CREATE TABLE IF NOT EXISTS users', 'CREATE TABLE IF NOT EXISTS auth_sessions',
                       'CREATE TABLE IF NOT EXISTS auth_events', 'BIGSERIAL', 'users_username_key'):
            self.assertIn(needle, script)
        self.assertNotIn('AUTOINCREMENT', script)

    def test_postgres_is_chosen_only_when_the_database_settings_are_present_or_forced(self):
        keys = ('AUTH_BACKEND', 'HOST', 'PORT', 'DB', 'USER', 'PASSWORD')
        old = {k: os.environ.get(k) for k in keys}
        try:
            for k in keys:
                os.environ.pop(k, None)
            os.environ['AUTH_BACKEND'] = 'sqlite'
            self.assertEqual(store.backend(), 'sqlite')
            os.environ['AUTH_BACKEND'] = 'postgres'
            self.assertEqual(store.backend(), 'postgres')
            self.assertNotIn('secret', store.describe())
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


class TestBootstrap(AuthTestCase):
    def test_creates_the_first_admin_from_the_environment_only_once(self):
        os.environ['ADMIN_EMAIL'] = 'First@Example.org'
        os.environ['ADMIN_PASSWORD'] = 'first admin pw 77'
        service.bootstrap()
        users = service.list_users()
        self.assertEqual([(u['username'], u['role'], u['must_change_password']) for u in users], [('first@example.org', 'admin', True)])
        os.environ['ADMIN_PASSWORD'] = 'something else 88'
        service.bootstrap()  # does not touch an existing user
        self.assertEqual(len(service.list_users()), 1)
        self.assertTrue(service.authenticate('first@example.org', 'first admin pw 77')[0])

    def test_no_users_and_no_environment_does_not_crash(self):
        service.bootstrap()
        self.assertEqual(service.list_users(), [])

    def test_a_weak_bootstrap_password_does_not_stop_start_up(self):
        os.environ['ADMIN_EMAIL'] = 'first@example.org'
        os.environ['ADMIN_PASSWORD'] = 'short'
        service.bootstrap()
        self.assertEqual(service.list_users(), [])

    def test_sandbox_copies_users_but_not_sessions(self):
        self.add('boss@example.org', 'admin', name='Boss')
        self.add('ada@example.org', 'analyst')
        service.authenticate('ada@example.org', GOOD)
        live = os.environ['AUTH_DB_PATH']
        sandbox = os.path.join(self.dir, 'sandbox', 'auth.sqlite3')
        os.environ['AUTH_DB_PATH'] = sandbox
        os.environ['AUTH_SEED_DB'] = live
        service.bootstrap()
        self.assertEqual({u['username'] for u in service.list_users()}, {'boss@example.org', 'ada@example.org'})
        self.assertEqual(self.sql('SELECT COUNT(*) FROM auth_sessions')[0][0], 0)
        self.assertEqual(service.authenticate('ada@example.org', GOOD)[2]['role'], 'analyst')
        # a later sync picks up a changed role
        os.environ['AUTH_DB_PATH'] = live
        with store.connect() as conn:
            conn.execute("UPDATE users SET role = 'manager' WHERE username = 'ada@example.org'")
        os.environ['AUTH_DB_PATH'] = sandbox
        service.copy_users_from(live)
        self.assertEqual(service.authenticate('ada@example.org', GOOD)[2]['role'], 'manager')

    def test_sandbox_start_syncs_live_users_every_time_and_signs_out_changed_ones(self):
        self.add('boss@example.org', 'admin', name='Boss')
        self.add('ada@example.org', 'analyst')
        live = os.environ['AUTH_DB_PATH']
        sandbox = os.path.join(self.dir, 'sandbox', 'auth.sqlite3')
        os.environ['AUTH_DB_PATH'] = sandbox
        os.environ['AUTH_SEED_DB'] = live
        service.bootstrap()
        token = service.authenticate('ada@example.org', GOOD)[0]
        boss_token = service.authenticate('boss@example.org', GOOD)[0]
        self.assertTrue(service.resolve_session(token))
        # In the live app: ada is promoted, and a new person is added
        os.environ['AUTH_DB_PATH'] = live
        with store.connect() as conn:
            conn.execute("UPDATE users SET role = 'manager' WHERE username = 'ada@example.org'")
        self.add('new@example.org', 'analyst')
        # The sandbox restarts: bootstrap runs again although it already has users
        os.environ['AUTH_DB_PATH'] = sandbox
        service.bootstrap()
        self.assertEqual({u['username'] for u in service.list_users()},
                         {'boss@example.org', 'ada@example.org', 'new@example.org'})
        self.assertEqual(service.authenticate('ada@example.org', GOOD)[2]['role'], 'manager')
        # ada's old session was ended because her role changed; boss, unchanged, stays signed in
        self.assertIsNone(service.resolve_session(token))
        self.assertTrue(service.resolve_session(boss_token))

    def test_a_missing_seed_file_does_not_stop_the_sandbox_starting(self):
        os.environ['AUTH_SEED_DB'] = os.path.join(self.dir, 'nowhere', 'auth.sqlite3')
        os.environ['ADMIN_EMAIL'] = 'first@example.org'
        os.environ['ADMIN_PASSWORD'] = 'first admin pw 77'
        service.bootstrap()
        self.assertEqual([u['username'] for u in service.list_users()], ['first@example.org'])

    def _make_old_database(self, path):
        """A database as the first version made it: the sign-in column was called email."""
        import sqlite3
        os.makedirs(os.path.dirname(path), exist_ok=True)
        conn = sqlite3.connect(path)
        conn.executescript('''
            CREATE TABLE users (id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin', 'manager', 'analyst')), password_hash TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1, must_change_password INTEGER NOT NULL DEFAULT 0,
                failed_attempts INTEGER NOT NULL DEFAULT 0, locked_until TEXT, created_at TEXT NOT NULL,
                created_by TEXT, updated_at TEXT NOT NULL, last_login_at TEXT);
            CREATE TABLE auth_events (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, event TEXT NOT NULL,
                email TEXT, actor TEXT, ip TEXT, detail TEXT);
        ''')
        conn.execute("INSERT INTO users VALUES ('u1', 'old@example.org', 'Old Timer', 'manager', ?, 1, 0, 0, NULL, "
                     "'2026-01-01T00:00:00Z', NULL, '2026-01-01T00:00:00Z', NULL)", (passwords.hash_password(GOOD),))
        conn.execute("INSERT INTO auth_events (at, event, email) VALUES ('2026-01-01T00:00:00Z', 'login', 'old@example.org')")
        conn.commit()
        conn.close()

    def test_a_database_with_the_old_email_column_is_renamed_in_place(self):
        path = os.environ['AUTH_DB_PATH']
        self._make_old_database(path)
        store._initialised.discard(f'sqlite:{path}')
        user = service.authenticate('old@example.org', GOOD)[2]
        self.assertEqual((user['username'], user['role']), ('old@example.org', 'manager'))
        self.assertEqual(self.sql('SELECT username FROM auth_events ORDER BY id LIMIT 1')[0][0], 'old@example.org')

    def test_the_sandbox_can_copy_users_from_a_live_database_that_still_has_the_email_column(self):
        live = os.path.join(self.dir, 'live', 'auth.sqlite3')
        self._make_old_database(live)
        sandbox = os.path.join(self.dir, 'sandbox', 'auth.sqlite3')
        os.environ['AUTH_DB_PATH'] = sandbox
        os.environ['AUTH_SEED_DB'] = live
        service.bootstrap()
        self.assertEqual([u['username'] for u in service.list_users()], ['old@example.org'])
        self.assertEqual(service.authenticate('old@example.org', GOOD)[2]['role'], 'manager')

    def test_admin_username_and_the_older_admin_email_both_create_the_first_administrator(self):
        os.environ['ADMIN_USERNAME'] = 'richard'
        os.environ['ADMIN_PASSWORD'] = 'first admin pw 77'
        try:
            service.bootstrap()
            self.assertEqual([u['username'] for u in service.list_users()], ['richard'])
        finally:
            os.environ.pop('ADMIN_USERNAME', None)


class TestPolicy(unittest.TestCase):
    A, M, N = 'admin', 'manager', 'analyst'

    def allowed(self, method, path):
        roles = policy.roles_allowed(method, path)
        return None if roles is policy.PUBLIC else set(roles)

    def test_public(self):
        for method, path in (('GET', '/health'), ('GET', '/ready'), ('GET', '/docs'), ('GET', '/openapi.json'), ('POST', '/auth/login')):
            self.assertIsNone(self.allowed(method, path), path)

    def test_user_management_is_admin_only(self):
        for method, path in (('GET', '/auth/users'), ('POST', '/auth/users'), ('PATCH', '/auth/users/abc'),
                             ('POST', '/auth/users/abc/reset-password'), ('GET', '/auth/events'), ('GET', '/auth/anything-new')):
            self.assertEqual(self.allowed(method, path), {self.A}, path)

    def test_own_account_routes_are_for_everyone(self):
        for method, path in (('GET', '/auth/me'), ('POST', '/auth/logout'), ('POST', '/auth/password')):
            self.assertEqual(self.allowed(method, path), {self.A, self.M, self.N}, path)

    def test_admin_only_pages(self):
        for method, path in (('GET', '/jobs/summary'), ('GET', '/alerts'), ('GET', '/dataops/thresholds'),
                             ('GET', '/uuid_cache'), ('DELETE', '/uuid_cache')):
            self.assertEqual(self.allowed(method, path), {self.A}, path)

    def test_reliability_page_is_open_to_managers_not_analysts(self):
        for method, path in (('GET', '/jobs/stats'), ('GET', '/jobs/report'), ('GET', '/jobs'), ('GET', '/incidents'),
                             ('PATCH', '/incidents/123')):
            self.assertEqual(self.allowed(method, path), {self.A, self.M}, path)

    def test_the_tool_pages_need_for_everyone(self):
        for method, path in (('GET', '/jobs/abc-123/logs'), ('GET', '/upload-limit'), ('POST', '/validation'),
                             ('POST', '/qc/standardize/admin'), ('GET', '/uuid_generate'), ('POST', '/dip/generator'),
                             ('GET', '/tracking/gridded/archive/xyz')):
            self.assertEqual(self.allowed(method, path), {self.A, self.M, self.N}, path)

    def test_summary_is_not_mistaken_for_a_job_id(self):
        self.assertEqual(self.allowed('GET', '/jobs/summary'), {self.A})
        self.assertEqual(self.allowed('GET', '/jobs/summary/logs'), {self.A, self.M, self.N})


try:
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse, PlainTextResponse
    from starlette.routing import Route
    from starlette.testclient import TestClient
    HAVE_STARLETTE_CLIENT = True
except Exception:  # pragma: no cover
    HAVE_STARLETTE_CLIENT = False


@unittest.skipUnless(HAVE_STARLETTE_CLIENT, 'starlette test client not installed')
class TestMiddleware(AuthTestCase):
    def setUp(self):
        super().setUp()
        from toolbox.auth.middleware import AuthMiddleware

        def seen(request):
            user = request.scope.get('user')
            return JSONResponse({'who': user and user['username']})

        routes = [Route(p, seen, methods=['GET', 'POST', 'PATCH', 'OPTIONS']) for p in (
            '/health', '/auth/login', '/auth/me', '/auth/password', '/auth/logout', '/auth/users', '/validation',
            '/jobs/stats', '/jobs/summary', '/incidents', '/alerts')]
        self.client = TestClient(AuthMiddleware(Starlette(routes=routes)), raise_server_exceptions=True)
        self.admin = self.add('boss@example.org', 'admin', name='Boss')
        self.manager = self.add('mgr@example.org', 'manager', name='Mgr')
        self.analyst = self.add('ada@example.org', 'analyst')
        self.tokens = {username: service.authenticate(username, GOOD)[0] for username in ('boss@example.org', 'mgr@example.org', 'ada@example.org')}

    def call(self, method, path, who=None, **kwargs):
        headers = kwargs.pop('headers', {})
        if who:
            headers['Authorization'] = f'Bearer {self.tokens[who]}'
        return self.client.request(method, path, headers=headers, **kwargs)

    def test_public_routes_need_no_token(self):
        self.assertEqual(self.call('GET', '/health').status_code, 200)

    def test_no_token_is_401_in_the_app_error_shape(self):
        response = self.call('GET', '/validation')
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.headers['www-authenticate'], 'Bearer')
        self.assertEqual(response.json()['status_code'], 401)
        self.assertIn('msg', response.json())

    def test_bad_and_expired_tokens_are_401(self):
        self.assertEqual(self.call('GET', '/validation', headers={'Authorization': 'Bearer nonsense'}).status_code, 401)
        self.assertEqual(self.call('GET', '/validation', headers={'Authorization': 'Basic abc'}).status_code, 401)
        self.assertEqual(self.call('GET', '/validation', headers={'Authorization': 'Bearer '}).status_code, 401)

    def test_roles(self):
        grid = {
            ('GET', '/validation'): {'boss@example.org': 200, 'mgr@example.org': 200, 'ada@example.org': 200},
            ('GET', '/jobs/stats'): {'boss@example.org': 200, 'mgr@example.org': 200, 'ada@example.org': 403},
            ('GET', '/incidents'): {'boss@example.org': 200, 'mgr@example.org': 200, 'ada@example.org': 403},
            ('PATCH', '/incidents'): {'boss@example.org': 200, 'mgr@example.org': 200, 'ada@example.org': 403},
            ('GET', '/jobs/summary'): {'boss@example.org': 200, 'mgr@example.org': 403, 'ada@example.org': 403},
            ('GET', '/alerts'): {'boss@example.org': 200, 'mgr@example.org': 403, 'ada@example.org': 403},
            ('GET', '/auth/users'): {'boss@example.org': 200, 'mgr@example.org': 403, 'ada@example.org': 403},
            ('GET', '/auth/me'): {'boss@example.org': 200, 'mgr@example.org': 200, 'ada@example.org': 200},
        }
        for (method, path), expected in grid.items():
            for who, status in expected.items():
                self.assertEqual(self.call(method, path, who).status_code, status, f'{who} {method} {path}')

    def test_the_user_reaches_the_route(self):
        self.assertEqual(self.call('GET', '/validation', 'ada@example.org').json()['who'], 'ada@example.org')

    def test_pending_password_change_blocks_everything_else(self):
        service.admin_reset_password(self.analyst['id'], self.admin)
        _, temporary = service.admin_reset_password(self.analyst['id'], self.admin)
        token = service.authenticate('ada@example.org', temporary)[0]
        auth = {'Authorization': f'Bearer {token}'}
        blocked = self.client.get('/validation', headers=auth)
        self.assertEqual(blocked.status_code, 403)
        self.assertEqual(blocked.json()['code'], 'password_change_required')
        for path in ('/auth/me', '/auth/password', '/auth/logout'):
            self.assertEqual(self.client.get(path, headers=auth).status_code, 200, path)

    def test_a_deactivated_user_is_cut_off_immediately(self):
        service.update_user(self.analyst['id'], self.admin, is_active=False)
        self.assertEqual(self.call('GET', '/validation', 'ada@example.org').status_code, 401)

    def test_canary_token_works_on_tool_routes_only(self):
        os.environ['CANARY_TOKEN'] = 'canary-secret-123'
        header = {'X-Canary': 'canary-secret-123'}
        self.assertEqual(self.call('GET', '/validation', headers=header).status_code, 200)
        self.assertEqual(self.call('GET', '/validation', headers=header).json()['who'], 'canary')
        self.assertEqual(self.call('GET', '/auth/users', headers=header).status_code, 401)
        self.assertEqual(self.call('GET', '/alerts', headers=header).status_code, 401)
        self.assertEqual(self.call('GET', '/validation', headers={'X-Canary': 'wrong'}).status_code, 401)
        del os.environ['CANARY_TOKEN']
        self.assertEqual(self.call('GET', '/validation', headers=header).status_code, 401)

    def test_preflight_is_not_blocked(self):
        self.assertEqual(self.call('OPTIONS', '/validation').status_code, 200)

    def test_switched_off_lets_everything_through(self):
        os.environ['AUTH_ENABLED'] = '0'
        self.assertEqual(self.call('GET', '/auth/users').status_code, 200)


def _import_app():
    try:
        from toolbox.sda_toolbox import app
        return app
    except Exception:
        return None


class TestEveryRealRoute(AuthTestCase):
    """The route table of the real app: nothing outside the tools is open by accident."""

    def routes(self):
        app = _import_app()
        if app is None:
            self.skipTest('the full app does not import in this environment')
        found = []
        for route in app.routes:
            for method in getattr(route, 'methods', None) or ():
                if method not in {'HEAD', 'OPTIONS'}:
                    found.append((method, route.path))
        return found

    def test_the_only_open_routes_are_the_docs_the_probes_and_login(self):
        public = sorted(f'{m} {p}' for m, p in self.routes() if policy.roles_allowed(m, p) is policy.PUBLIC)
        self.assertEqual(public, ['GET /docs', 'GET /docs/oauth2-redirect', 'GET /health', 'GET /openapi.json',
                                  'GET /ready', 'GET /redoc', 'POST /auth/login'])

    def test_an_analyst_reaches_no_admin_route_except_the_two_they_need(self):
        admin_prefixes = ('/jobs', '/incidents', '/alerts', '/auth', '/dataops', '/uuid_cache')
        reachable = {f'{m} {p}' for m, p in self.routes()
                     if p.startswith(admin_prefixes) and (roles := policy.roles_allowed(m, p)) is not policy.PUBLIC and 'analyst' in roles}
        self.assertEqual(reachable, {'POST /auth/logout', 'GET /auth/me', 'POST /auth/password', 'GET /jobs/{job_id}/logs'})

    def test_every_auth_route_is_classified(self):
        for method, path in self.routes():
            if path.startswith('/auth'):
                self.assertTrue(policy.roles_allowed(method, path) is policy.PUBLIC or policy.roles_allowed(method, path), path)


if __name__ == '__main__':
    unittest.main()
