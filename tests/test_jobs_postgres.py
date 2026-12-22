"""The job history, incidents, alert log and UUID reserve on Postgres.

The first class needs no database: it checks how the app chooses between SQLite and Postgres. The others run on a
real Postgres and are skipped unless you point them at a throwaway database:

    JOBS_PG_TEST_HOST=127.0.0.1 JOBS_PG_TEST_PORT=5432 JOBS_PG_TEST_DB=toolbox_test \\
    JOBS_PG_TEST_USER=postgres JOBS_PG_TEST_PASSWORD=... python -m unittest tests.test_jobs_postgres

The database name must contain "test". These tests DROP and recreate the job tables there, so never point them at
the live database. They do not read .env.

Run this file on its own when the JOBS_PG_TEST_* settings are present: the Postgres classes change the process's
job-tracker settings, so tests.test_reliability and the other SQLite suites need a separate run.
"""
from datetime import datetime, timedelta, timezone
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

os.environ.setdefault('JOBS_DB_PATH', os.path.join(tempfile.mkdtemp(prefix='jobs-pg-test-'), 'jobs.sqlite3'))

from toolbox.job_tracker import alerts, incidents, pg, stats, store  # noqa: E402

TEST_KEYS = ('HOST', 'PORT', 'DB', 'USER', 'PASSWORD')
ENV_KEYS = ('JOBS_BACKEND', 'JOBS_DB_PATH', 'UUID_CACHE_DB_PATH', 'APP_ENV', 'ALERT_WEBHOOK_URL', 'ALERT_EMAIL_TO',
            'ALERT_COOLDOWN_SCALE', 'PUBLIC_BASE_URL', 'JOBS_DB_POOL', *TEST_KEYS)


def _test_database() -> dict | None:
    settings = {key: os.environ.get(f'JOBS_PG_TEST_{key}') for key in TEST_KEYS}
    if not all(settings.values()) or 'test' not in settings['DB'].lower():
        return None
    return settings


class BackendChoice(unittest.TestCase):
    """Which database the job tracker uses. No connection is made."""

    def setUp(self):
        self._old = {k: os.environ.get(k) for k in ('JOBS_BACKEND', 'JOBS_DB_PATH', 'UUID_CACHE_DB_PATH')}
        for key in self._old:
            os.environ.pop(key, None)
        self.addCleanup(self._restore)

    def _restore(self):
        for key, value in self._old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_database_settings_mean_postgres(self):
        with mock.patch.object(pg, 'settings', return_value={'host': 'h'}):
            self.assertTrue(pg.use_postgres())

    def test_no_database_settings_mean_sqlite(self):
        with mock.patch.object(pg, 'settings', return_value=None):
            self.assertFalse(pg.use_postgres())

    def test_an_explicit_file_path_means_sqlite_even_with_database_settings(self):
        os.environ['JOBS_DB_PATH'] = '/tmp/jobs.sqlite3'
        with mock.patch.object(pg, 'settings', return_value={'host': 'h'}):
            self.assertFalse(pg.use_postgres())
            self.assertFalse(pg.use_postgres('JOBS_DB_PATH'))
            self.assertTrue(pg.use_postgres('UUID_CACHE_DB_PATH'))  # its own path is not set

    def test_the_setting_wins_over_everything(self):
        os.environ['JOBS_DB_PATH'] = '/tmp/jobs.sqlite3'
        os.environ['JOBS_BACKEND'] = 'postgres'
        with mock.patch.object(pg, 'settings', return_value=None):
            self.assertTrue(pg.use_postgres())
        os.environ['JOBS_BACKEND'] = 'sqlite'
        with mock.patch.object(pg, 'settings', return_value={'host': 'h'}):
            self.assertFalse(pg.use_postgres())

    def test_app_env_is_live_unless_sandbox(self):
        old = os.environ.get('APP_ENV')
        try:
            os.environ.pop('APP_ENV', None)
            self.assertEqual(pg.app_env(), 'live')
            os.environ['APP_ENV'] = ' Sandbox '
            self.assertEqual(pg.app_env(), 'sandbox')
            os.environ['APP_ENV'] = 'production'
            self.assertEqual(pg.app_env(), 'live')
        finally:
            if old is None:
                os.environ.pop('APP_ENV', None)
            else:
                os.environ['APP_ENV'] = old

    def test_placeholders_and_percent_signs(self):
        self.assertEqual(pg.translate('SELECT 1 WHERE a = ? AND b LIKE \'x%\'', True),
                         "SELECT 1 WHERE a = %s AND b LIKE 'x%%'")
        self.assertEqual(pg.translate("SELECT 'interrupted%'", False), "SELECT 'interrupted%'")

    def test_sqlite_keeps_its_own_lock_and_tie_break(self):
        import sqlite3

        conn = sqlite3.connect(':memory:')
        self.assertEqual(pg.tiebreak(conn, 'started_at', 'id'), 'rowid DESC')
        pg.lock(conn, 'incidents')  # BEGIN IMMEDIATE: must not raise
        conn.close()


@unittest.skipUnless(_test_database(), 'set JOBS_PG_TEST_HOST/PORT/DB/USER/PASSWORD to a throwaway database')
class PostgresCase(unittest.TestCase):
    TABLES = 'jobs, incidents, alerts_sent, uuid_reserve, job_instances'

    def setUp(self):
        self._old = {k: os.environ.get(k) for k in ENV_KEYS}
        for key in ENV_KEYS:
            os.environ.pop(key, None)
        for key, value in _test_database().items():
            os.environ[key] = value
        os.environ['JOBS_BACKEND'] = 'postgres'
        self.addCleanup(self._restore)
        # The tests call the heartbeat and the sweep themselves; no background thread.
        beat = mock.patch.object(store, 'HEARTBEAT_SECONDS', 0)
        beat.start()
        self.addCleanup(beat.stop)
        # Alerts are delivered inline: one queued on the worker thread by an earlier test would otherwise be sent
        # later, to the webhook a later test sets up.
        inline = mock.patch.object(alerts, 'RUN_INLINE', True)
        inline.start()
        self.addCleanup(inline.stop)
        pg.reset_cache()
        store._pg_ready = False
        store._instance_registered = False
        self._sql(f'DROP TABLE IF EXISTS {self.TABLES}')

    def _restore(self):
        for key, value in self._old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        pg.reset_cache()
        store._pg_ready = False

    def _sql(self, sql, params=()):
        import psycopg2

        conn = psycopg2.connect(host=os.environ['HOST'], port=os.environ['PORT'], dbname=os.environ['DB'],
                                user=os.environ['USER'], password=os.environ['PASSWORD'])
        try:
            with conn, conn.cursor() as cursor:
                cursor.execute(sql, params)
                return cursor.fetchall() if cursor.description else None
        finally:
            conn.close()

    def _failed(self, tool='tool_a', label='Tool A', error_type='ValueError', **kw):
        job = store.start_job(tool, label, 'POST', f'/{tool}', None, **kw)
        store.finish_job(job, 'failed', 500, 'boom', error_category='code_error', error_type=error_type,
                         error_detail='boom', traceback_hash='h1')
        return job

    def _done(self, tool='tool_a', label='Tool A'):
        job = store.start_job(tool, label, 'POST', f'/{tool}', None)
        store.finish_job(job, 'completed', 200)
        return job


class PostgresJobs(PostgresCase):
    def test_missing_tables_are_created_on_first_use(self):
        store.get_summary()
        found = self._sql("SELECT to_regclass('jobs'), to_regclass('incidents'), to_regclass('alerts_sent')")[0]
        self.assertTrue(all(found))

    def test_a_database_that_already_has_the_tables_starts_quietly(self):
        store.get_summary()  # creates them
        pg.reset_cache()
        store._pg_ready = False
        with self.assertNoLogs('toolbox.job_tracker.pg', level='WARNING'):
            store.get_summary()

    def test_starts_empty(self):
        self.assertEqual(store.get_summary(), {'active': 0, 'completed': 0, 'failed': 0, 'total': 0})
        self.assertEqual(store.get_recent(), [])
        self.assertEqual(store.get_incidents(), [])

    def test_a_job_from_start_to_finish(self):
        job = store.start_job('tool_a', 'Tool A', 'POST', '/tool_a', '10.0.0.1', input_bytes=123,
                              client_job_id='abc', username='richard')
        self.assertEqual(store.get_summary()['active'], 1)
        self.assertEqual(store.get_status_by_client_id('abc'), 'active')
        store.set_stage(job, 'reading the upload')
        self.assertEqual(store.get_run_by_client_id('abc'), {'status': 'active', 'stage': 'reading the upload'})
        store.finish_job(job, 'completed', 200, data_warning='2 rows had no ward')
        self.assertEqual(store.get_summary(), {'active': 0, 'completed': 1, 'failed': 0, 'total': 1})
        row = store.get_recent()[0]
        self.assertEqual((row['id'], row['status'], row['username'], row['input_bytes']),
                         (job, 'completed', 'richard', 123))
        self.assertGreaterEqual(row['duration_ms'], 0)
        self.assertEqual(len(store.get_recent(has_warning=True)), 1)
        self.assertEqual(store.get_recent(status='failed'), [])

    def test_the_sandbox_is_kept_apart(self):
        self._done()
        os.environ['APP_ENV'] = 'sandbox'
        self.assertEqual(store.get_summary()['total'], 0)
        self._failed()
        self.assertEqual(len(store.get_incidents()), 1)
        os.environ['APP_ENV'] = 'live'
        self.assertEqual(store.get_summary(), {'active': 0, 'completed': 1, 'failed': 0, 'total': 1})
        self.assertEqual(store.get_incidents(), [])
        os.environ['APP_ENV'] = 'sandbox'
        sandbox_incident = store.get_incidents()[0]['id']
        os.environ['APP_ENV'] = 'live'
        with self.assertRaises(incidents.IncidentError) as caught:
            store.patch_incident(sandbox_incident, {'status': 'acknowledged'})
        self.assertEqual(caught.exception.status_code, 404)

    def _status(self):
        return {r[0]: (r[1], r[2]) for r in self._sql('SELECT id, status, error_category FROM jobs')}

    def _other_instance(self, instance, last_seen):
        """A job started by another copy of the app, whose heartbeat was last seen at `last_seen` (None: no row)."""
        job = store.start_job('tool_a', 'Tool A', 'POST', '/a', None)
        self._sql('UPDATE jobs SET instance_id = %s WHERE id = %s', (instance, job))
        if last_seen:
            self._sql('INSERT INTO job_instances (id, env, started_at, last_seen) VALUES (%s, %s, %s, %s)',
                      (instance, 'live', last_seen, last_seen))
        return job

    def test_jobs_are_stamped_with_this_process_and_it_beats(self):
        job = store.start_job('tool_a', 'Tool A', 'POST', '/a', None)
        self.assertEqual(self._sql('SELECT instance_id FROM jobs WHERE id = %s', (job,))[0][0], store.INSTANCE_ID)
        self.assertEqual(self._sql('SELECT env FROM job_instances WHERE id = %s', (store.INSTANCE_ID,)), [('live',)])

    def test_the_restart_sweep_takes_older_jobs_from_before_instance_tracking(self):
        # Jobs a previous version left behind (no instance id) that started before this process did.
        old_live = store.start_job('tool_a', 'Tool A', 'POST', '/a', None)
        os.environ['APP_ENV'] = 'sandbox'
        sandbox = store.start_job('tool_a', 'Tool A', 'POST', '/a', None)
        os.environ['APP_ENV'] = 'live'
        self._sql('UPDATE jobs SET started_at = %s, instance_id = NULL WHERE id IN (%s, %s)',
                  ('2000-01-01T00:00:00+00:00', old_live, sandbox))
        newer = store.start_job('tool_a', 'Tool A', 'POST', '/a', None)
        self._sql('UPDATE jobs SET started_at = %s, instance_id = NULL WHERE id = %s', ('2999-01-01T00:00:00+00:00', newer))
        store._reconcile_stale_active_jobs(startup=True)
        status = self._status()
        self.assertEqual(status[old_live], ('failed', 'interrupted'))
        self.assertEqual(status[sandbox][0], 'active')
        self.assertEqual(status[newer][0], 'active')

    def test_a_running_copy_keeps_its_jobs_through_another_copys_start(self):
        fresh = datetime.now(timezone.utc).isoformat()
        theirs = self._other_instance('other-replica', fresh)
        self._sql('UPDATE jobs SET started_at = %s WHERE id = %s', ('2000-01-01T00:00:00+00:00', theirs))  # long run
        mine = store.start_job('tool_a', 'Tool A', 'POST', '/a', None)
        store._reconcile_stale_active_jobs(startup=True)
        store._reconcile_stale_active_jobs(startup=False)
        status = self._status()
        self.assertEqual(status[theirs][0], 'active')
        self.assertEqual(status[mine][0], 'active')

    def test_the_jobs_of_a_copy_that_stopped_beating_are_swept_by_the_survivors(self):
        stale = (datetime.now(timezone.utc) - timedelta(seconds=store.INSTANCE_STALE_SECONDS + 60)).isoformat()
        crashed = self._other_instance('crashed-replica', stale)
        no_row = self._other_instance('never-beat', None)
        mine = store.start_job('tool_a', 'Tool A', 'POST', '/a', None)
        store._reconcile_stale_active_jobs(startup=False)          # a heartbeat's sweep, not a restart
        status = self._status()
        self.assertEqual(status[crashed], ('failed', 'interrupted'))
        self.assertEqual(status[no_row], ('failed', 'interrupted'))
        self.assertEqual(status[mine][0], 'active')
        self.assertEqual(store.get_incidents(), [])                 # interrupted runs open no incident

    def test_a_clean_shutdown_hands_its_jobs_over_at_once(self):
        store.start_job('tool_a', 'Tool A', 'POST', '/a', None)
        with mock.patch.object(store, '_heartbeat_stop'):
            store._sign_off()
        self.assertEqual(self._sql('SELECT id FROM job_instances WHERE id = %s', (store.INSTANCE_ID,)), [])

    def test_a_job_swept_by_mistake_still_ends_with_its_result(self):
        stale = (datetime.now(timezone.utc) - timedelta(seconds=store.INSTANCE_STALE_SECONDS + 60)).isoformat()
        job = self._other_instance('slow-replica', stale)
        store._reconcile_stale_active_jobs(startup=False)
        store.finish_job(job, 'completed', 200)
        self.assertEqual(self._status()[job], ('completed', None))

    def test_without_instance_tracking_the_old_rule_applies(self):
        store.get_summary()                                          # tables made
        with mock.patch.object(store, '_instances_supported', False):
            job = store.start_job('tool_a', 'Tool A', 'POST', '/a', None)
            self.assertIsNone(self._sql('SELECT instance_id FROM jobs WHERE id = %s', (job,))[0][0])
            self._sql('UPDATE jobs SET started_at = %s WHERE id = %s', ('2000-01-01T00:00:00+00:00', job))
            store._reconcile_stale_active_jobs(startup=False)
            self.assertEqual(self._status()[job][0], 'active')       # only a restart uses the old rule
            store._reconcile_stale_active_jobs(startup=True)
            self.assertEqual(self._status()[job], ('failed', 'interrupted'))


class PostgresIncidents(PostgresCase):
    def test_failures_open_one_incident_and_two_good_runs_close_it(self):
        self._failed()
        self._failed()
        found = store.get_incidents()
        self.assertEqual((len(found), found[0]['failure_count'], found[0]['status']), (1, 2, 'open'))
        self._done()
        self.assertEqual(store.get_incidents()[0]['status'], 'open')
        self._done()
        closed = store.get_incidents()[0]
        self.assertEqual((closed['status'], closed['resolved_by']), ('resolved', 'auto'))
        self.assertIsNotNone(closed['duration_seconds'])

    def test_a_person_can_acknowledge_and_resolve(self):
        self._failed()
        incident = store.get_incidents()[0]['id']
        self.assertEqual(store.patch_incident(incident, {'status': 'acknowledged'})['status'], 'acknowledged')
        with self.assertRaises(incidents.IncidentError) as caught:
            store.patch_incident(incident, {'status': 'resolved'})
        self.assertEqual(caught.exception.status_code, 422)
        done = store.patch_incident(incident, {'status': 'resolved', 'resolution': 'Fixed the join',
                                               'resolved_by': 'richard'})
        self.assertEqual((done['status'], done['resolved_by']), ('resolved', 'richard'))
        self.assertEqual(len(store.get_incidents(status='resolved')), 1)
        self.assertEqual(store.get_incidents(status='open'), [])

    def test_failures_at_the_same_moment_open_one_incident(self):
        jobs = [store.start_job('tool_a', 'Tool A', 'POST', '/a', None) for _ in range(8)]
        barrier = threading.Barrier(len(jobs))
        errors = []

        def finish(job_id):
            try:
                barrier.wait(timeout=10)
                store.finish_job(job_id, 'failed', 500, 'boom', error_category='code_error',
                                 error_type='ValueError', error_detail='boom', traceback_hash='h1')
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=finish, args=(j,)) for j in jobs]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual(errors, [])
        found = store.get_incidents()
        self.assertEqual((len(found), found[0]['failure_count']), (1, len(jobs)))

    def test_interrupted_runs_are_not_counted(self):
        job = store.start_job('tool_a', 'Tool A', 'POST', '/a', None)
        store.finish_job(job, 'failed', None, 'restart', error_category='interrupted', error_type='Interrupted')
        self.assertEqual(store.get_incidents(), [])


class PostgresStatsAndAlerts(PostgresCase):
    def test_success_rate_and_comparison(self):
        for _ in range(3):
            self._done()
        self._failed()
        out = store.get_stats('7d')
        self.assertEqual((out['overall']['completed'], out['overall']['failed_counted']), (3, 1))
        self.assertAlmostEqual(out['overall']['success_rate'], 0.75)
        self.assertEqual(len(out['by_tool']), 1)
        comparison = store.get_comparison('7d')
        self.assertEqual(comparison['current']['overall']['completed'], 3)
        self.assertIsInstance(comparison['previous_covered_days'], int)
        os.environ['APP_ENV'] = 'sandbox'
        self.assertEqual(store.get_stats('7d')['overall']['completed'], 0)

    def test_the_cooldown_claim(self):
        first = alerts._claim('A1', 'tool_a', 'k1', 'sev3', 'one', 3600)
        self.assertIsInstance(first, int)
        self.assertIsNone(alerts._claim('A1', 'tool_a', 'k1', 'sev3', 'one again', 3600))
        self.assertIsInstance(alerts._claim('A1', 'tool_a', 'k2', 'sev3', 'other key', 3600), int)
        os.environ['APP_ENV'] = 'sandbox'
        self.assertIsInstance(alerts._claim('A1', 'tool_a', 'k1', 'sev3', 'sandbox is separate', 3600), int)

    def test_an_alert_is_sent_recorded_and_not_repeated(self):
        bodies = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                bodies.append(self.rfile.read(int(self.headers.get('Content-Length', 0))))
                self.send_response(200)
                self.end_headers()

            def log_message(self, *a):
                pass

        server = HTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        os.environ['ALERT_WEBHOOK_URL'] = f'http://127.0.0.1:{server.server_port}/hook'
        alerts.RUN_INLINE = True
        self.addCleanup(setattr, alerts, 'RUN_INLINE', False)
        self._failed()
        self.assertEqual(len(bodies), 1)
        recent = alerts.recent_alerts()
        self.assertEqual([(r['rule'], r['channels']) for r in recent], [('A1', ['webhook'])])
        self._failed()  # the same incident: no second A1
        self.assertEqual(len([r for r in alerts.recent_alerts() if r['rule'] == 'A1']), 1)
        alerts._prune(alerts._now())
        self.assertEqual(len(alerts.recent_alerts()), 1)

    def test_the_periodic_checks_run(self):
        store.start_job('tool_a', 'Tool A', 'POST', '/a', None)
        self.assertEqual(alerts.run_periodic_checks(), [])  # no channel is set, so nothing is queued


class PostgresConnections(PostgresCase):
    def test_a_connection_the_server_dropped_is_replaced(self):
        store.get_summary()
        pool = pg._get_pool()
        with pool._lock:
            for raw in pool._idle:
                raw.close()
                pool._last_used[id(raw)] = 0.0  # long idle, so it is tested before use
        self.assertEqual(store.get_summary()['total'], 0)

    def test_an_unreachable_database_raises_and_the_next_call_tries_again(self):
        os.environ['PORT'] = '1'
        pg.reset_cache()
        with self.assertRaises(Exception):
            store.get_summary()
        os.environ['PORT'] = _test_database()['PORT']
        pg.reset_cache()
        self.assertEqual(store.get_summary()['total'], 0)

    def test_a_burst_of_calls_waits_for_a_free_connection(self):
        os.environ['JOBS_DB_POOL'] = '2'
        pg.reset_cache()
        results, errors = [], []

        def call():
            try:
                results.append(store.get_summary()['total'])
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=call) for _ in range(12)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual((errors, len(results)), ([], 12))


class PostgresUuidReserve(PostgresCase):
    def setUp(self):
        super().setUp()
        try:
            from toolbox.tools import helper
        except Exception as exc:  # noqa: BLE001 - the app's own configuration files are needed to import it
            self.skipTest(f'toolbox.tools.helper cannot be imported here: {exc}')
        self.helper = helper
        helper._pg_uuid_ready = False

    def test_reserve_search_count_and_clear(self):
        h = self.helper
        self.assertEqual(h.uuid_cache_stats(), {'count': 0, 'oldest': None, 'newest': None})
        self.assertEqual(h.reserve_uuids(['a', 'b', 'b']), {'a', 'b'})
        self.assertEqual(h.reserve_uuids(['b', 'c']), {'c'})  # b was reserved first
        self.assertEqual(h.search_uuid_cache_many(['a', 'c', 'zzz']), {'a', 'c'})
        self.assertTrue(h.search_uuid_cache('a'))
        stats_now = h.uuid_cache_stats()
        self.assertEqual(stats_now['count'], 3)
        self.assertTrue(stats_now['oldest'].endswith('+00:00'))
        self.assertEqual(h.clear_uuid_cache(), 3)
        self.assertEqual(h.search_uuid_cache_many(['a']), set())

    def test_the_sandbox_has_its_own_reserve(self):
        h = self.helper
        h.reserve_uuids(['live-1'])
        os.environ['APP_ENV'] = 'sandbox'
        self.assertEqual(h.search_uuid_cache_many(['live-1']), set())
        self.assertEqual(h.reserve_uuids(['live-1']), {'live-1'})
        self.assertEqual(h.clear_uuid_cache(), 1)
        os.environ['APP_ENV'] = 'live'
        self.assertTrue(h.search_uuid_cache('live-1'))

    def test_ten_thousand_at_once(self):
        import time
        import uuid

        wanted = [str(uuid.uuid4()) for _ in range(10_000)]
        started = time.monotonic()
        self.assertEqual(len(self.helper.reserve_uuids(wanted)), 10_000)
        self.assertEqual(len(self.helper.search_uuid_cache_many(wanted)), 10_000)
        self.assertLess(time.monotonic() - started, 10)

    def test_two_requests_for_the_same_uuid_cannot_both_win(self):
        wins, barrier = [], threading.Barrier(6)

        def reserve():
            barrier.wait(timeout=10)
            wins.append(self.helper.reserve_uuids(['same']))

        threads = [threading.Thread(target=reserve) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual(sum(len(w) for w in wins), 1)


if __name__ == '__main__':
    unittest.main()
