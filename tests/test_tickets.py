"""Tickets (toolbox/tickets): who may see and change what, deadlines, and the Slack posts.

Only the standard library is needed. The routes and the real app's route table are checked in test_auth and
test_h7_routes when FastAPI is installed.
"""
import copy
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from toolbox.auth import passwords, policy, service as auth_service, store  # noqa: E402
from toolbox.auth.service import AuthError  # noqa: E402
from toolbox.tickets import asana, config, notify, service  # noqa: E402

passwords.SCRYPT_N = 2 ** 10
GOOD = 'correct horse 42'
ENV_KEYS = ('AUTH_DB_PATH', 'AUTH_BACKEND', 'APP_ENV', 'TICKET_WEBHOOK_URL', 'ALERT_WEBHOOK_URL', 'ALERT_WEBHOOK_FORMAT',
            'TICKET_SLACK_STATUS', 'TICKET_SLACK_HERE', 'TICKET_PRIORITY_SCHEME', 'TICKET_MAX_PER_HOUR', 'TICKET_OWNERS',
            'PUBLIC_BASE_URL', 'ASANA_TOKEN', 'ASANA_FIXES_TASK', 'ASANA_FEATURES_TASK', 'ASANA_AUTO', 'ASANA_SYNC_STATUS',
            'ASANA_ASSIGNEE', 'ASANA_DUE_BUFFER_HOURS', 'ASANA_FIELDS', 'ASANA_COMMENTS')


def _enum(gid, name, options):
    return {'gid': str(gid), 'name': name, 'resource_subtype': 'enum',
            'enum_options': [{'gid': str(gid + 1 + i), 'name': option, 'enabled': True} for i, option in enumerate(options)]}


# The Data Engineering Board's fields as Asana shows them on a task (ids made up for the tests).
FAKE_BOARD = [
    _enum(9100, 'Priority', ['Critical', 'High', 'Medium', 'Low']),
    _enum(9200, 'Data Source', ['Database', 'API', 'File System', 'Stream', 'Documentation']),
    _enum(9300, 'Jira priority', ['Highest', 'High', 'Medium', 'Low', 'Lowest']),
    {'gid': '9400', 'name': 'Jira start date', 'resource_subtype': 'date'},
    _enum(9500, 'Jira status', ['TO-DO', 'In Progress', 'Backlog', 'Done', 'Selected for Development']),
]
# field ids: Priority 9100 (Critical 9101, High 9102, Medium 9103, Low 9104); Jira priority 9300 (Highest 9301, High 9302,
# Medium 9303, Low 9304); Jira start date 9400; Jira status 9500 (TO-DO 9501, In Progress 9502, Backlog 9503, Done 9504,
# Selected for Development 9505)


class TicketCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self._old = {k: os.environ.get(k) for k in ENV_KEYS}
        for key in ENV_KEYS:
            os.environ.pop(key, None)
        os.environ['AUTH_DB_PATH'] = os.path.join(self.dir, 'auth.sqlite3')
        os.environ['AUTH_BACKEND'] = 'sqlite'
        auth_service.reset_rate_limits()
        self.posts = []
        self._post = notify._post
        notify._post = lambda body: self.posts.append(body)
        notify.RUN_INLINE = True
        # Asana: nothing leaves the process. Every call the code would make is recorded in self.asana_calls.
        self.asana_calls = []
        self.asana_fail = None  # a function (method, path) -> an AsanaError to raise, or None
        self.asana_board = copy.deepcopy(FAKE_BOARD)  # the custom fields the parent task shows
        asana._catalog_cache.clear()
        self._real_request = asana._request
        asana._request = self._fake_asana
        asana.RUN_INLINE = True
        self.asana_next = 1500000000000001
        self.ada = self.person('ada@example.org', 'Ada Obi', 'analyst')
        self.bola = self.person('bola', 'Bola Ade', 'analyst')
        self.root = self.person('root.admin', 'Root Admin', 'admin')
        self.mgr = self.person('manager@example.org', 'Mia Manager', 'manager')

    def _fake_asana(self, method, path, data=None, query=''):
        self.asana_calls.append((method, path, data, query))
        if self.asana_fail:
            error = self.asana_fail(method, path)
            if error:
                raise error
        if method == 'GET':
            return {'data': {'custom_fields': self.asana_board}}
        if method == 'POST':
            gid = str(self.asana_next)
            self.asana_next += 1
            return {'data': {'gid': gid, 'permalink_url': f'https://app.asana.com/1/13025/project/12/task/{gid}'}}
        return {'data': {}}

    def tearDown(self):
        notify._post = self._post
        notify.RUN_INLINE = False
        asana._request = self._real_request
        asana.RUN_INLINE = False
        for key, value in self._old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(self.dir, ignore_errors=True)

    def person(self, username, name, role):
        user, _ = auth_service.create_user(username, name, role, GOOD, must_change_password=False, actor='test')
        return user

    def raise_ticket(self, user=None, **kw):
        values = dict(title='Gridded H2H times out', description='It timed out at 600 s.', type_=0, tool='Tracking · Gridded H2H',
                      page='Gridded H2H', rank=1, client='Chrome 130')
        values.update(kw)
        return service.create_ticket(user or self.ada, **values)

    def slack_on(self):
        os.environ['TICKET_WEBHOOK_URL'] = 'https://hooks.slack.test/T/B/x'

    def asana_on(self, **extra):
        os.environ.update({'ASANA_TOKEN': 'tok-SECRET-123', 'ASANA_FIXES_TASK': '111', 'ASANA_FEATURES_TASK': '222',
                           'TICKET_MAX_PER_HOUR': '50', **extra})

    def events_for(self, user, number):
        return [e['text'] for e in service.get_ticket(user, number)['events']]


class TestRaising(TicketCase):
    def test_numbers_start_at_1001_and_count_up(self):
        a, b = self.raise_ticket(), self.raise_ticket(title='Second')
        self.assertEqual((a['number'], b['number']), (1001, 1002))

    def test_new_ticket_records_the_priority_the_reporter_chose(self):
        t = self.raise_ticket(rank=0)
        self.assertEqual(t['status'], 'new')
        self.assertEqual(t['priority']['label'], 'Urgent')
        self.assertEqual(t['reporter_rank'], 0)
        self.assertEqual(t['requester'], 'ada@example.org')

    def test_validation(self):
        for bad in (dict(title='   '), dict(title='x' * 121), dict(type_=9), dict(type_='1'), dict(rank=4), dict(rank=-1),
                    dict(job_id='bad id!'), dict(description='y' * 4001)):
            with self.assertRaises(AuthError) as ctx:
                self.raise_ticket(**bad)
            self.assertEqual(ctx.exception.status_code, 422, bad)

    def test_job_id_is_kept(self):
        self.assertEqual(self.raise_ticket(job_id='job-5821')['job_id'], 'job-5821')

    def test_five_an_hour_then_a_polite_refusal(self):
        for i in range(5):
            self.raise_ticket(title=f'T{i}')
        with self.assertRaises(AuthError) as ctx:
            self.raise_ticket(title='one more')
        self.assertEqual(ctx.exception.status_code, 429)
        self.raise_ticket(user=self.bola)  # the limit is per person

    def test_the_canary_cannot_raise_tickets(self):
        with self.assertRaises(AuthError) as ctx:
            self.raise_ticket(user={'id': 'canary', 'username': 'canary', 'name': 'Canary', 'role': 'analyst'})
        self.assertEqual(ctx.exception.status_code, 403)


class TestWhoSeesWhat(TicketCase):
    def test_a_person_sees_only_their_own(self):
        mine, theirs = self.raise_ticket(), self.raise_ticket(user=self.bola, title='Bola problem')
        self.assertEqual([t['number'] for t in service.my_tickets(self.ada)['tickets']], [mine['number']])
        self.assertEqual(service.get_ticket(self.ada, mine['number'])['title'], 'Gridded H2H times out')
        with self.assertRaises(AuthError) as ctx:
            service.get_ticket(self.ada, theirs['number'])
        self.assertEqual(ctx.exception.status_code, 404)  # not 403: it does not confirm the ticket exists

    def test_admin_sees_everything_and_the_browser_details(self):
        t = self.raise_ticket()
        full = service.get_ticket(self.root, t['number'])
        self.assertEqual(full['client'], 'Chrome 130')
        self.assertNotIn('client', service.get_ticket(self.ada, t['number']))
        self.assertEqual(len(service.list_tickets(status='all')), 1)

    def test_a_manager_is_not_a_triager(self):
        t = self.raise_ticket()
        with self.assertRaises(AuthError) as ctx:
            service.update_ticket(t['number'], self.mgr, status='progress')
        self.assertEqual(ctx.exception.status_code, 403)
        with self.assertRaises(AuthError):
            service.get_ticket(self.mgr, t['number'])  # nor a reader of other people's tickets

    def test_unknown_numbers_are_not_found(self):
        for number in (1, 999, 5000, 'abc', None):
            with self.assertRaises(AuthError) as ctx:
                service.get_ticket(self.root, number)
            self.assertEqual(ctx.exception.status_code, 404)

    def test_sandbox_tickets_stay_in_the_sandbox(self):
        self.raise_ticket()
        os.environ['APP_ENV'] = 'sandbox'
        self.assertEqual(service.list_tickets(status='all'), [])
        sandbox = self.raise_ticket(title='sandbox only')
        os.environ.pop('APP_ENV')
        self.assertEqual([t['title'] for t in service.list_tickets(status='all')], ['Gridded H2H times out'])
        with self.assertRaises(AuthError):
            service.get_ticket(self.root, sandbox['number'])


class TestTriage(TicketCase):
    def test_status_owner_and_priority_each_leave_a_line_of_activity(self):
        t = self.raise_ticket()
        n = t['number']
        service.update_ticket(n, self.root, status='triaged')
        service.update_ticket(n, self.root, owner='Data team')
        done = service.update_ticket(n, self.root, rank=0)
        self.assertEqual((done['status'], done['owner'], done['rank']), ('triaged', 'Data team', 0))
        self.assertEqual(done['reporter_rank'], 1)  # what the reporter chose is kept
        kinds = [e['kind'] for e in done['events']]
        self.assertEqual(kinds, ['created', 'status', 'owner', 'priority'])
        self.assertIn('from Normal'.replace('Normal', 'High'), done['events'][3]['text'])

    def test_no_change_no_event(self):
        t = self.raise_ticket()
        out = service.update_ticket(t['number'], self.root, status='new', rank=1, owner='')
        self.assertEqual(len(out['events']), 1)

    def test_owner_must_come_from_the_list(self):
        t = self.raise_ticket()
        with self.assertRaises(AuthError) as ctx:
            service.update_ticket(t['number'], self.root, owner='Somebody Else')
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(service.update_ticket(t['number'], self.root, owner='Mia Manager')['owner'], 'Mia Manager')
        self.assertIn('Mia Manager', service.owners())
        self.assertNotIn('Ada Obi', service.owners())  # analysts do not triage

    def test_resolving_and_reopening(self):
        t = self.raise_ticket()
        done = service.update_ticket(t['number'], self.root, status='resolved')
        self.assertTrue(done['resolved_at'])
        self.assertIsNone(done['due'])
        back = service.update_ticket(t['number'], self.root, status='progress')
        self.assertIsNone(back['resolved_at'])
        self.assertIsNotNone(back['due'])

    def test_bad_values(self):
        t = self.raise_ticket()
        for kw in (dict(status='bogus'), dict(rank=7), dict(rank=True)):
            with self.assertRaises(AuthError) as ctx:
                service.update_ticket(t['number'], self.root, **kw)
            self.assertEqual(ctx.exception.status_code, 422)


class TestDeadlines(TicketCase):
    def test_reply_deadline_then_fix_deadline(self):
        t = self.raise_ticket(rank=0)  # Urgent: reply in 1 h, fix in 8 h
        self.assertEqual(t['due']['kind'], 'Reply')
        self.assertLessEqual(t['due']['remaining_minutes'], 60)
        self.assertGreater(t['due']['remaining_minutes'], 55)
        after = service.update_ticket(t['number'], self.root, status='triaged')
        self.assertEqual(after['due']['kind'], 'Fix')
        self.assertGreater(after['due']['remaining_minutes'], 7 * 60)

    def test_an_old_ticket_is_overdue(self):
        t = self.raise_ticket(rank=0)
        old = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat(timespec='microseconds')
        with store.connect() as conn:
            conn.execute('UPDATE tickets SET created_at = ?', (old,))
        self.assertLess(service.get_ticket(self.root, t['number'])['due']['remaining_minutes'], 0)
        self.assertEqual(service.stats()['overdue'], 1)

    def test_changing_the_scheme_changes_labels_not_stored_data(self):
        t = self.raise_ticket(rank=0)
        os.environ['TICKET_PRIORITY_SCHEME'] = 'A'
        self.assertEqual(service.get_ticket(self.root, t['number'])['priority']['label'], 'P1 · Critical')
        os.environ['TICKET_PRIORITY_SCHEME'] = 'C'
        self.assertEqual(service.get_ticket(self.root, t['number'])['priority']['label'], 'Needed today')
        os.environ['TICKET_PRIORITY_SCHEME'] = 'nonsense'
        self.assertEqual(config.scheme_key(), 'B')


class TestConversation(TicketCase):
    def test_reporter_comment_and_the_dot(self):
        t = self.raise_ticket()
        n = t['number']
        service.update_ticket(n, self.root, status='progress')
        service.add_comment(self.root, n, 'Looking at the grid size now.')
        mine = service.my_tickets(self.ada)
        self.assertEqual(mine['unread'], 1)  # the team spoke after the reporter last looked
        service.mark_seen(self.ada, n)
        self.assertEqual(service.my_tickets(self.ada)['unread'], 0)
        service.add_comment(self.ada, n, 'Thanks. It is the Kebbi file.')
        self.assertEqual(service.my_tickets(self.ada)['unread'], 0)  # their own comment is not news to them

    def test_a_reply_to_a_waiting_ticket_puts_it_back_in_the_queue(self):
        t = self.raise_ticket()
        service.update_ticket(t['number'], self.root, status='waiting')
        out = service.add_comment(self.ada, t['number'], 'Here is the file name: kebbi.csv')
        self.assertEqual(out['status'], 'triaged')

    def test_internal_notes_are_invisible_to_the_reporter(self):
        t = self.raise_ticket()
        n = t['number']
        service.add_comment(self.root, n, 'Probably the same as TK-1040.', internal=True)
        service.add_comment(self.root, n, 'We are on it.')
        texts_admin = [e['text'] for e in service.get_ticket(self.root, n)['events']]
        texts_ada = [e['text'] for e in service.get_ticket(self.ada, n)['events']]
        self.assertIn('Probably the same as TK-1040.', texts_admin)
        self.assertNotIn('Probably the same as TK-1040.', texts_ada)
        self.assertIn('We are on it.', texts_ada)
        with self.assertRaises(AuthError) as ctx:
            service.add_comment(self.ada, n, 'sneaky', internal=True)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_the_reporter_sees_the_team_not_the_admin_name(self):
        t = self.raise_ticket()
        service.update_ticket(t['number'], self.root, status='progress')
        text = ' '.join(e['text'] for e in service.get_ticket(self.ada, t['number'])['events'])
        self.assertIn('The support team moved the status', text)
        self.assertNotIn('Root Admin', text)

    def test_the_reporter_reads_you_not_their_own_name(self):
        t = self.raise_ticket(job_id='job-5821')
        service.add_comment(self.ada, t['number'], 'It also fails on the second file.')
        events = service.get_ticket(self.ada, t['number'])['events']
        self.assertEqual(events[0]['text'], 'You raised this ticket from failed job job-5821')
        self.assertEqual(events[1]['who'], 'You')
        admin_view = service.get_ticket(self.root, t['number'])['events']
        self.assertEqual(admin_view[0]['text'], 'Raised by Ada Obi from failed job job-5821')

    def test_nobody_comments_on_someone_elses_ticket_or_a_closed_one(self):
        t = self.raise_ticket()
        with self.assertRaises(AuthError) as ctx:
            service.add_comment(self.bola, t['number'], 'hello')
        self.assertEqual(ctx.exception.status_code, 404)
        service.update_ticket(t['number'], self.root, status='resolved')
        with self.assertRaises(AuthError) as ctx:
            service.add_comment(self.ada, t['number'], 'still broken')
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(AuthError):
            service.add_comment(self.root, t['number'], '   ')


class TestFilters(TicketCase):
    def test_queue_filters_and_order(self):
        low = self.raise_ticket(rank=3, title='Idea: add Zamfara', tool='Microplan · DIP Generator')
        urgent = self.raise_ticket(rank=0, title='Down!')
        closed = self.raise_ticket(rank=1, title='Old one')
        service.update_ticket(closed['number'], self.root, status='resolved')
        titles = lambda **kw: [t['title'] for t in service.list_tickets(**kw)]  # noqa: E731
        self.assertEqual(titles(), ['Down!', 'Idea: add Zamfara'])  # open only, most urgent first
        self.assertEqual(titles(status='all')[-1], 'Old one')  # resolved last
        self.assertEqual(titles(status='resolved'), ['Old one'])
        self.assertEqual(titles(rank=3), ['Idea: add Zamfara'])
        self.assertEqual(titles(tool='Microplan · DIP Generator'), ['Idea: add Zamfara'])
        self.assertEqual(titles(search='zamfara'), ['Idea: add Zamfara'])
        self.assertEqual(titles(search=f"TK-{urgent['number']}"), ['Down!'])
        self.assertEqual(titles(search=str(low['number'])), ['Idea: add Zamfara'])
        self.assertEqual(titles(search='ada obi', status='all').__len__(), 3)
        self.assertEqual(titles(search="x' OR 1=1 --"), [])  # parameters, not string-building
        with self.assertRaises(AuthError):
            service.list_tickets(status='bogus')

    def test_stats(self):
        self.raise_ticket()
        b = self.raise_ticket()
        service.update_ticket(b['number'], self.root, owner='Data team')
        done = self.raise_ticket()
        service.update_ticket(done['number'], self.root, status='resolved')
        self.assertEqual(service.stats(), {'open': 2, 'overdue': 0, 'unassigned': 1, 'resolved': 1, 'new': 2})
        self.assertEqual(service.tool_names(), ['Tracking · Gridded H2H'])


class TestSlack(TicketCase):
    def test_nothing_is_posted_without_a_webhook(self):
        self.raise_ticket()
        self.assertEqual(self.posts, [])

    def test_a_new_ticket_posts_a_card(self):
        self.slack_on()
        os.environ['PUBLIC_BASE_URL'] = 'https://toolbox.example.org/'
        t = self.raise_ticket(rank=1, job_id='job-5821')
        self.assertEqual(len(self.posts), 1)
        body = self.posts[0]
        self.assertIn('TK-1001', body['text'])
        card = body['attachments'][0]
        self.assertEqual(card['color'], '#eb6834')
        dump = json.dumps(card)
        self.assertIn('Ada Obi', dump)
        self.assertIn('job-5821', dump)
        self.assertIn(f"https://toolbox.example.org/?ticket={t['number']}", dump)
        self.assertNotIn('here', body['text'].lower().split('ticket')[0])  # only the top rank adds @here

    def test_here_only_for_the_top_priority_and_it_can_be_switched_off(self):
        self.slack_on()
        self.raise_ticket(rank=0)
        self.assertIn('<!here>', json.dumps(self.posts[-1]))
        os.environ['TICKET_SLACK_HERE'] = '0'
        self.raise_ticket(rank=0, title='again')
        self.assertNotIn('<!here>', json.dumps(self.posts[-1]))

    def test_markup_in_a_title_cannot_ping_the_channel(self):
        self.slack_on()
        self.raise_ticket(title='<!channel> <https://evil.example|click> & more')
        dump = json.dumps(self.posts[-1]['attachments'])
        self.assertNotIn('<!channel>', dump)
        self.assertNotIn('<https://evil', dump)
        self.assertIn('&lt;!channel&gt;', dump)

    def test_changes_post_unless_status_posts_are_off(self):
        self.slack_on()
        t = self.raise_ticket(rank=1)
        service.update_ticket(t['number'], self.root, status='progress')
        service.update_ticket(t['number'], self.root, owner='Data team')
        service.update_ticket(t['number'], self.root, rank=0)
        texts = [p['text'] for p in self.posts[1:]]
        self.assertEqual(len(texts), 3)
        self.assertIn('moved to In progress', texts[0])
        self.assertIn('owned by Data team', texts[1])
        self.assertTrue(texts[2].startswith('@here'))  # priority raised to the top rank
        os.environ['TICKET_SLACK_STATUS'] = '0'
        service.update_ticket(t['number'], self.root, status='resolved')
        self.assertEqual(len(self.posts), 4)

    def test_a_reporter_reply_posts_but_an_internal_note_does_not(self):
        self.slack_on()
        t = self.raise_ticket()
        before = len(self.posts)
        service.add_comment(self.root, t['number'], 'private', internal=True)
        service.add_comment(self.root, t['number'], 'public reply')
        self.assertEqual(len(self.posts), before)
        service.add_comment(self.ada, t['number'], 'more detail')
        self.assertEqual(len(self.posts), before + 1)
        self.assertIn('new reply from Ada Obi', self.posts[-1]['text'])
        self.assertNotIn('more detail', json.dumps(self.posts[-1]))  # the words stay in the Toolbox

    def test_ticket_webhook_wins_over_the_alert_webhook(self):
        os.environ['ALERT_WEBHOOK_URL'] = 'https://hooks.slack.test/alerts'
        self.assertEqual(notify.webhook_url(), 'https://hooks.slack.test/alerts')
        self.slack_on()
        self.assertEqual(notify.webhook_url(), 'https://hooks.slack.test/T/B/x')

    def test_other_webhook_formats_get_a_plain_line(self):
        os.environ['ALERT_WEBHOOK_URL'] = 'https://discord.test/hook'
        os.environ['ALERT_WEBHOOK_FORMAT'] = 'discord'
        self.raise_ticket()
        self.assertEqual(list(self.posts[0]), ['content'])
        os.environ['ALERT_WEBHOOK_FORMAT'] = 'teams_workflow'
        self.raise_ticket(title='teams')
        self.assertEqual(self.posts[-1]['type'], 'message')

    def test_a_failing_post_never_breaks_the_request(self):
        self.slack_on()
        notify._post = self._post  # the real one, pointed at nothing reachable
        os.environ['TICKET_WEBHOOK_URL'] = 'http://127.0.0.1:9/never'
        self.assertEqual(self.raise_ticket()['number'], 1001)


class TestAsana(TicketCase):
    def posts_made(self):
        return [c for c in self.asana_calls if c[0] == 'POST']

    def puts_made(self):
        return [c for c in self.asana_calls if c[0] == 'PUT']

    def test_nothing_is_sent_without_a_token_and_a_parent_task(self):
        self.raise_ticket()
        self.assertEqual(self.asana_calls, [])
        self.assertIsNone(service.get_ticket(self.root, 1001)['asana_url'])
        os.environ['ASANA_TOKEN'] = 'tok'  # a token alone is not enough
        self.assertFalse(asana.configured())
        self.raise_ticket(title='again')
        self.assertEqual(self.asana_calls, [])

    def test_fix_types_go_under_fixes_and_the_rest_under_features(self):
        self.asana_on()
        for type_, parent in ((0, '111'), (1, '111'), (2, '222'), (3, '222'), (4, '222')):
            self.asana_calls.clear()
            self.raise_ticket(type_=type_, title=f'type {type_}')
            method, path, _, query = self.posts_made()[0]
            self.assertEqual((method, path), ('POST', f'/tasks/{parent}/subtasks'), type_)
            self.assertIn('opt_fields=gid,permalink_url', query)

    def test_when_only_one_parent_is_set_it_is_used_for_every_ticket(self):
        os.environ.update({'ASANA_TOKEN': 'tok', 'ASANA_FEATURES_TASK': '222'})
        self.raise_ticket(type_=0)
        self.assertEqual(self.posts_made()[0][1], '/tasks/222/subtasks')
        os.environ['ASANA_FIXES_TASK'] = 'not-a-number'  # a mistyped id is ignored, not sent in a web address
        self.raise_ticket(type_=1, title='second')
        self.assertEqual(self.posts_made()[1][1], '/tasks/222/subtasks')

    def test_the_subtask_carries_the_ticket_and_nothing_private(self):
        self.asana_on(PUBLIC_BASE_URL='https://toolbox.example.org/')
        self.raise_ticket(title='Gridded H2H times out', description='Timed out after 600 s.', job_id='job-5821')
        data = self.posts_made()[0][2]
        self.assertEqual(data['name'], 'TK-1001 · Gridded H2H times out')
        notes = data['notes']
        for expected in ('TK-1001', 'Something is broken', 'High', 'Ada Obi', 'Tracking · Gridded H2H', 'job-5821',
                         'Timed out after 600 s.', 'https://toolbox.example.org/?ticket=1001'):
            self.assertIn(expected, notes)
        self.assertNotIn('Chrome 130', notes)  # the reporter's browser details stay in the Toolbox
        self.assertNotIn('ada@example.org', json.dumps(data))

    def test_the_assignee_is_me_unless_set_or_switched_off(self):
        self.asana_on()
        self.raise_ticket()
        self.assertEqual(self.posts_made()[0][2]['assignee'], 'me')
        self.asana_calls.clear()
        os.environ['ASANA_ASSIGNEE'] = 'richard@example.org'
        self.raise_ticket(title='two')
        self.assertEqual(self.posts_made()[0][2]['assignee'], 'richard@example.org')
        self.asana_calls.clear()
        os.environ['ASANA_ASSIGNEE'] = 'none'
        self.raise_ticket(title='three')
        self.assertNotIn('assignee', self.posts_made()[0][2])

    def test_the_due_date_is_the_buffer_plus_the_fix_target_of_the_priority(self):
        self.asana_on()
        # High (rank 1) has a 24 hour fix target in scheme B, so 24 + 24 = 48 hours after it was raised.
        t = self.raise_ticket(rank=1)
        created = datetime.fromisoformat(service.get_ticket(self.root, t['number'])['created_at'])
        self.assertEqual(self.posts_made()[0][2]['due_on'], (created + timedelta(hours=48)).date().isoformat())
        self.asana_calls.clear()
        os.environ['ASANA_DUE_BUFFER_HOURS'] = '0'
        t = self.raise_ticket(rank=0, title='urgent')  # Urgent: 8 hours
        created = datetime.fromisoformat(service.get_ticket(self.root, t['number'])['created_at'])
        self.assertEqual(self.posts_made()[0][2]['due_on'], (created + timedelta(hours=8)).date().isoformat())
        os.environ['ASANA_DUE_BUFFER_HOURS'] = 'soon'  # not a number: back to 24
        self.assertEqual(asana.due_buffer_hours(), 24)

    def test_the_board_fields_are_filled_from_the_ticket(self):
        self.asana_on()
        t = self.raise_ticket(rank=1)  # High
        created = datetime.fromisoformat(service.get_ticket(self.root, t['number'])['created_at']).date().isoformat()
        self.assertEqual([c[0] for c in self.asana_calls], ['POST', 'GET', 'PUT'])
        self.assertIn('custom_fields.enum_options.name', self.asana_calls[1][3])
        self.assertEqual(self.asana_calls[2][1], '/tasks/1500000000000001')
        self.assertEqual(self.asana_calls[2][2]['custom_fields'], {
            '9100': '9102',          # Priority: High
            '9300': '9302',          # Jira priority: High
            '9500': '9503',          # Jira status: Backlog (a new ticket)
            '9400': {'date': created},  # Jira start date: the day it was raised
        })
        self.assertNotIn('9200', self.asana_calls[2][2]['custom_fields'])  # Data Source is left alone
        self.assertEqual(self.events_for(self.root, t['number'])[-1].count('Could not set'), 0)

    def test_every_rank_maps_to_a_priority_and_a_jira_priority(self):
        self.asana_on()
        catalog = asana._catalog('111')
        expected = {0: ('9101', '9301'), 1: ('9102', '9302'), 2: ('9103', '9303'), 3: ('9104', '9304')}
        for rank, (priority, jira) in expected.items():
            values, missing = asana.custom_fields_for(catalog, {'rank': rank, 'status': 'new', 'created_at': '2026-12-01T00:00:00+00:00'},
                                                      priority=True, status=False, start=False)
            self.assertEqual((values['9100'], values['9300'], missing), (priority, jira, []), rank)

    def test_fields_are_looked_up_once_an_hour_not_for_every_ticket(self):
        self.asana_on()
        self.raise_ticket()
        self.raise_ticket(title='second')
        self.assertEqual([c[0] for c in self.asana_calls].count('GET'), 1)

    def test_a_field_the_board_lacks_is_reported_not_fatal(self):
        self.asana_on()
        self.asana_board = [f for f in self.asana_board if f['name'] != 'Jira status']
        t = self.raise_ticket()
        view = service.get_ticket(self.root, t['number'])
        self.assertTrue(view['asana_url'])
        self.assertIn('Could not set Jira status (Backlog) (not on the board)', ' '.join(self.events_for(self.root, t['number'])))
        self.assertNotIn('9500', json.dumps(self.puts_made()[0][2]))

    def test_the_board_cannot_be_read_but_the_task_is_still_made(self):
        self.asana_on()
        self.asana_fail = lambda method, path: asana.AsanaError('Could not reach Asana.') if method == 'GET' else None
        t = self.raise_ticket()
        self.assertTrue(service.get_ticket(self.root, t['number'])['asana_url'])
        self.assertIn('Could not set the board fields (Could not reach Asana.)', ' '.join(self.events_for(self.root, t['number'])))
        self.assertEqual(self.puts_made(), [])

    def test_the_fields_can_be_switched_off(self):
        self.asana_on(ASANA_FIELDS='0')
        self.raise_ticket()
        self.assertEqual([c[0] for c in self.asana_calls], ['POST'])
        self.assertIn('due_on', self.posts_made()[0][2])  # the assignee and due date are not part of this switch

    def test_the_link_is_kept_for_administrators_only(self):
        self.asana_on()
        t = self.raise_ticket()
        admin_view = service.get_ticket(self.root, t['number'])
        self.assertEqual(admin_view['asana_gid'], '1500000000000001')
        self.assertTrue(admin_view['asana_url'].startswith('https://app.asana.com/'))
        self.assertTrue(any('Asana task created' in text for text in self.events_for(self.root, t['number'])))
        self.assertTrue(any(x['asana_url'] for x in service.list_tickets(status='all')))
        mine = service.my_tickets(self.ada)['tickets'][0]
        self.assertNotIn('asana_url', mine)
        self.assertNotIn('asana_gid', json.dumps(service.get_ticket(self.ada, t['number'])))
        self.assertFalse(any('Asana' in text for text in self.events_for(self.ada, t['number'])))
        self.assertEqual(service.my_tickets(self.ada)['unread'], 0)  # the note is not a reply to the reporter

    def test_a_link_that_is_not_on_asana_com_is_not_kept(self):
        self.asana_on()
        self.asana_calls.clear()
        original = self._fake_asana

        def odd(method, path, data=None, query=''):
            reply = original(method, path, data, query)
            if method == 'POST':
                reply['data']['permalink_url'] = 'https://evil.example/asana.com/task'
            return reply

        asana._request = odd
        self.raise_ticket()
        view = service.get_ticket(self.root, 1001)
        self.assertEqual(view['asana_gid'], '1500000000000001')
        self.assertIsNone(view['asana_url'])
        self.assertTrue(asana.is_asana_url('https://app.asana.com/0/1/2'))
        for bad in ('http://app.asana.com/x', 'https://asana.com.evil.example/x', 'javascript:alert(1)', ''):
            self.assertFalse(asana.is_asana_url(bad), bad)

    def test_a_failure_never_breaks_the_ticket_and_leaves_a_note(self):
        self.asana_on()
        self.asana_fail = lambda method, path: asana.AsanaError('Asana refused the token. Check ASANA_TOKEN.', 401)
        t = self.raise_ticket()
        self.assertEqual(t['number'], 1001)
        view = service.get_ticket(self.root, 1001)
        self.assertIsNone(view['asana_gid'])
        notes = ' '.join(self.events_for(self.root, 1001))
        self.assertIn('Could not create the Asana task: Asana refused the token', notes)
        self.assertNotIn('tok-SECRET', notes)

    def test_it_can_be_left_to_the_button(self):
        self.asana_on(ASANA_AUTO='0')
        t = self.raise_ticket()
        self.assertEqual(self.asana_calls, [])
        done = service.send_to_asana(self.root, t['number'])
        self.assertEqual(len(self.posts_made()), 1)
        self.assertTrue(done['asana_url'])
        again = service.send_to_asana(self.root, t['number'])  # pressing it twice makes no second task
        self.assertEqual(len(self.posts_made()), 1)
        self.assertEqual(again['asana_gid'], done['asana_gid'])

    def test_a_ticket_sent_later_gets_its_current_status(self):
        self.asana_on(ASANA_AUTO='0')
        t = self.raise_ticket()
        service.update_ticket(t['number'], self.root, status='progress')
        service.send_to_asana(self.root, t['number'])
        self.assertEqual(self.puts_made()[0][2]['custom_fields']['9500'], '9502')  # In Progress, not Backlog

    def test_only_an_administrator_can_use_the_button(self):
        self.asana_on(ASANA_AUTO='0')
        t = self.raise_ticket()
        for who in (self.ada, self.mgr):
            with self.assertRaises(AuthError) as ctx:
                service.send_to_asana(who, t['number'])
            self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(self.asana_calls, [])

    def test_the_button_says_so_when_asana_is_not_set_up_or_fails(self):
        t = self.raise_ticket()
        with self.assertRaises(AuthError) as ctx:
            service.send_to_asana(self.root, t['number'])
        self.assertEqual(ctx.exception.status_code, 409)
        self.asana_on(ASANA_AUTO='0')
        self.asana_fail = lambda method, path: asana.AsanaError('Could not reach Asana.') if method == 'POST' else None
        with self.assertRaises(AuthError) as ctx:
            service.send_to_asana(self.root, t['number'])
        self.assertEqual(ctx.exception.status_code, 502)
        self.assertIn('Could not create the Asana task: Could not reach Asana.', ' '.join(self.events_for(self.root, t['number'])))
        self.asana_fail = None  # and a retry works
        self.assertTrue(service.send_to_asana(self.root, t['number'])['asana_url'])

    def test_the_button_waits_for_a_task_that_is_being_made(self):
        self.asana_on(ASANA_AUTO='0')
        t = self.raise_ticket()
        service._asana_inflight.add(t['number'] - service.NUMBER_BASE)
        try:
            with self.assertRaises(AuthError) as ctx:
                service.send_to_asana(self.root, t['number'])
            self.assertEqual(ctx.exception.status_code, 409)
        finally:
            service._asana_inflight.clear()
        self.assertEqual(self.asana_calls, [])

    def test_status_changes_update_the_subtask_and_resolving_completes_it(self):
        self.asana_on()
        t = self.raise_ticket()
        gid = service.get_ticket(self.root, t['number'])['asana_gid']
        self.asana_calls.clear()
        service.update_ticket(t['number'], self.root, owner='Data team')
        self.assertEqual(self.asana_calls, [])  # an owner change is not shown in Asana
        service.update_ticket(t['number'], self.root, status='progress')
        service.update_ticket(t['number'], self.root, status='resolved')
        service.update_ticket(t['number'], self.root, status='triaged')
        self.assertEqual([(c[1], c[2]) for c in self.puts_made()], [
            (f'/tasks/{gid}', {'custom_fields': {'9500': '9502'}}),                    # In Progress
            (f'/tasks/{gid}', {'completed': True, 'custom_fields': {'9500': '9504'}}),   # Done
            (f'/tasks/{gid}', {'completed': False, 'custom_fields': {'9500': '9505'}}),  # reopened: Selected for Development
        ])

    def test_changing_the_priority_moves_the_due_date_and_the_priority_fields(self):
        self.asana_on()
        t = self.raise_ticket(rank=2)  # Normal
        created = datetime.fromisoformat(service.get_ticket(self.root, t['number'])['created_at'])
        self.asana_calls.clear()
        service.update_ticket(t['number'], self.root, rank=0)  # Urgent: 8 h + 24 h buffer
        _, path, data, _ = self.puts_made()[0]
        self.assertEqual(data['due_on'], (created + timedelta(hours=32)).date().isoformat())
        self.assertEqual(data['custom_fields'], {'9100': '9101', '9300': '9301'})
        self.assertNotIn('completed', data)

    def test_status_sync_can_be_switched_off_and_needs_a_subtask(self):
        self.asana_on(ASANA_SYNC_STATUS='0')
        t = self.raise_ticket()
        self.asana_calls.clear()
        service.update_ticket(t['number'], self.root, status='resolved')
        service.update_ticket(t['number'], self.root, rank=0)
        self.assertEqual(self.asana_calls, [])
        os.environ['ASANA_SYNC_STATUS'] = '1'
        os.environ.pop('ASANA_TOKEN')  # no token, no call
        service.update_ticket(t['number'], self.root, status='triaged')
        self.assertEqual(self.asana_calls, [])
        os.environ['ASANA_TOKEN'] = 'tok'
        plain = self.raise_ticket(title='no subtask')  # made before Asana had a subtask for it
        with service.store.connect() as conn:
            conn.execute('UPDATE tickets SET asana_gid = NULL, asana_url = NULL WHERE id = ?', (plain['number'] - service.NUMBER_BASE,))
        self.asana_calls.clear()
        service.update_ticket(plain['number'], self.root, status='resolved')
        self.assertEqual(self.asana_calls, [])

    def test_a_failed_sync_leaves_a_note_and_the_change_still_saves(self):
        self.asana_on()
        t = self.raise_ticket()
        self.asana_fail = lambda method, path: asana.AsanaError('Asana is limiting requests right now.', 429) if method == 'PUT' else None
        done = service.update_ticket(t['number'], self.root, status='resolved')
        self.assertEqual(done['status'], 'resolved')
        self.assertIn('Could not update the Asana task: Asana is limiting requests', ' '.join(self.events_for(self.root, t['number'])))

    def test_a_sync_that_cannot_set_a_field_says_so(self):
        self.asana_on()
        t = self.raise_ticket()
        self.asana_board = [f for f in self.asana_board if f['name'] != 'Jira status']
        asana._catalog_cache.clear()
        service.update_ticket(t['number'], self.root, status='resolved')
        notes = ' '.join(self.events_for(self.root, t['number']))
        self.assertIn('Updated the Asana task, but could not set Jira status (Done) (not on the board)', notes)
        self.assertEqual(self.puts_made()[-1][2], {'completed': True})  # the completion still went through

    def test_it_works_off_the_request_thread_as_it_does_in_production(self):
        import time

        asana.RUN_INLINE = False  # the real thing: a worker thread writes the link back to the database
        self.asana_on()
        t = self.raise_ticket()
        self.assertNotIn('asana_url', t)  # the person who raised it never sees the link, and does not wait for it
        deadline = time.time() + 5
        view = service.get_ticket(self.root, t['number'])
        while not view['asana_gid'] and time.time() < deadline:
            time.sleep(0.02)
            view = service.get_ticket(self.root, t['number'])
        self.assertTrue(view['asana_url'])
        self.assertEqual(service._asana_inflight, set())
        service.update_ticket(t['number'], self.root, status='resolved')
        deadline = time.time() + 5
        while not any(c[2] and c[2].get('completed') for c in self.puts_made()) and time.time() < deadline:
            time.sleep(0.02)
        self.assertTrue(any(c[2] and c[2].get('completed') for c in self.puts_made()))

    def test_slack_is_unchanged_and_independent(self):
        self.slack_on()
        self.asana_on()
        self.raise_ticket()
        self.assertEqual(len(self.posts), 1)
        self.assertNotIn('asana', json.dumps(self.posts[0]).lower())

    def test_the_sandbox_setting_turns_asana_off(self):
        self.asana_on(ASANA_TOKEN='')  # the sandbox compose file blanks the token
        self.raise_ticket()
        self.assertFalse(asana.configured())
        self.assertEqual(self.asana_calls, [])


class TestAsanaReplies(TicketCase):
    """Every reply on a ticket is also a comment on its Asana task. Internal notes never are."""

    def stories(self):
        return [c for c in self.asana_calls if c[0] == 'POST' and c[1].endswith('/stories')]

    def gid_of(self, ticket):
        return service.get_ticket(self.root, ticket['number'])['asana_gid']

    def test_a_reply_from_the_reporter_is_a_comment_on_the_task(self):
        self.asana_on()
        t = self.raise_ticket()
        self.asana_calls.clear()
        service.add_comment(self.ada, t['number'], 'It is the Kebbi file.')
        (method, path, data, _), = self.stories()
        self.assertEqual(path, f"/tasks/{self.gid_of(t)}/stories")
        self.assertEqual(set(data), {'text'})
        self.assertIn('Reply from Ada Obi (the reporter) on TK-1001 in the Toolbox:', data['text'])
        self.assertTrue(data['text'].endswith('It is the Kebbi file.'))

    def test_a_reply_from_the_support_team_is_a_comment_too(self):
        self.asana_on()
        t = self.raise_ticket()
        self.asana_calls.clear()
        service.add_comment(self.root, t['number'], 'We are looking at the grid size.')
        (_, _, data, _), = self.stories()
        self.assertIn('Reply from Root Admin (the support team) on TK-1001', data['text'])
        self.assertIn('We are looking at the grid size.', data['text'])

    def test_internal_notes_stay_in_the_toolbox(self):
        self.asana_on()
        t = self.raise_ticket()
        self.asana_calls.clear()
        service.add_comment(self.root, t['number'], 'Probably the same as TK-1040.', internal=True)
        self.assertEqual(self.stories(), [])
        self.assertNotIn('Probably', json.dumps(self.asana_calls))

    def test_nothing_else_about_the_reporter_goes_with_the_reply(self):
        self.asana_on()
        t = self.raise_ticket()
        self.asana_calls.clear()
        service.add_comment(self.ada, t['number'], 'Still failing.')
        sent = json.dumps(self.asana_calls)
        self.assertNotIn('Chrome 130', sent)
        self.assertNotIn('ada@example.org', sent)
        self.assertNotIn('tok-SECRET-123', sent)

    def test_status_changes_and_priority_changes_are_not_comments(self):
        self.asana_on()
        t = self.raise_ticket()
        self.asana_calls.clear()
        service.update_ticket(t['number'], self.root, status='progress', rank=0)
        service.update_ticket(t['number'], self.root, owner='Data team')
        self.assertEqual(self.stories(), [])

    def test_a_reply_that_wakes_a_waiting_ticket_is_posted_once(self):
        self.asana_on()
        t = self.raise_ticket()
        service.update_ticket(t['number'], self.root, status='waiting')
        self.asana_calls.clear()
        service.add_comment(self.ada, t['number'], 'Here is the file name: kebbi.csv')
        self.assertEqual(len(self.stories()), 1)

    def test_the_switch_the_token_and_the_subtask_each_matter(self):
        self.asana_on(ASANA_COMMENTS='0')
        t = self.raise_ticket()
        self.asana_calls.clear()
        service.add_comment(self.ada, t['number'], 'off')
        self.assertEqual(self.asana_calls, [])
        os.environ['ASANA_COMMENTS'] = '1'
        os.environ.pop('ASANA_TOKEN')
        service.add_comment(self.ada, t['number'], 'no token')
        self.assertEqual(self.asana_calls, [])
        os.environ['ASANA_TOKEN'] = 'tok'
        os.environ['ASANA_AUTO'] = '0'
        plain = self.raise_ticket(title='no subtask')  # nothing made it a task
        self.asana_calls.clear()
        service.add_comment(self.ada, plain['number'], 'no task yet')
        self.assertEqual(self.asana_calls, [])

    def test_status_sync_off_does_not_stop_the_comments(self):
        self.asana_on(ASANA_SYNC_STATUS='0')
        t = self.raise_ticket()
        self.asana_calls.clear()
        service.add_comment(self.ada, t['number'], 'hello')
        self.assertEqual(len(self.stories()), 1)

    def test_a_refused_comment_leaves_a_note_and_the_reply_still_saves(self):
        self.asana_on()
        t = self.raise_ticket()
        self.asana_fail = lambda method, path: asana.AsanaError('Asana is limiting requests right now.', 429) if path.endswith('/stories') else None
        out = service.add_comment(self.ada, t['number'], 'Please look at this.')
        self.assertIn('Please look at this.', ' '.join(e['text'] for e in out['events']))
        notes = ' '.join(self.events_for(self.root, t['number']))
        self.assertIn('Could not post a reply to the Asana task: Asana is limiting requests', notes)
        self.assertNotIn('Could not post', ' '.join(self.events_for(self.ada, t['number'])))  # the reporter never sees it

    def test_replies_sent_before_the_task_existed_are_posted_when_it_is_made(self):
        self.asana_on(ASANA_AUTO='0')
        t = self.raise_ticket()
        service.add_comment(self.ada, t['number'], 'First thing I noticed.')
        service.add_comment(self.root, t['number'], 'Thanks, checking.')
        service.add_comment(self.root, t['number'], 'An internal thought.', internal=True)
        self.assertEqual(self.asana_calls, [])
        service.send_to_asana(self.root, t['number'])
        texts = [c[2]['text'] for c in self.stories()]
        self.assertEqual(len(texts), 2)
        self.assertIn('First thing I noticed.', texts[0])
        self.assertIn('(the reporter)', texts[0])
        self.assertIn('Thanks, checking.', texts[1])
        self.assertIn('(the support team)', texts[1])
        self.assertNotIn('internal thought', json.dumps(self.asana_calls))
        self.asana_calls.clear()
        service.send_to_asana(self.root, t['number'])  # already has a task: nothing is posted twice
        self.assertEqual(self.asana_calls, [])

    def test_the_longest_reply_fits_in_one_comment(self):
        self.asana_on()
        t = self.raise_ticket()
        self.asana_calls.clear()
        service.add_comment(self.ada, t['number'], 'x' * config.LIMITS['comment'])
        self.assertLessEqual(len(self.stories()[0][2]['text']), asana.COMMENT_LIMIT)
        self.assertIn('x' * config.LIMITS['comment'], self.stories()[0][2]['text'])  # nothing of the reply is lost
        self.assertEqual(len(asana.comment_text({'number': 1001}, 'A', True, 'y' * 9000)), asana.COMMENT_LIMIT)

    def test_slack_still_hears_the_reporters_reply(self):
        self.slack_on()
        self.asana_on()
        t = self.raise_ticket()
        before = len(self.posts)
        service.add_comment(self.ada, t['number'], 'Still failing.')
        self.assertEqual(len(self.posts), before + 1)
        self.assertNotIn('Still failing.', json.dumps(self.posts[-1]))  # as before: the reply text is not posted to Slack

    def test_it_works_off_the_request_thread_as_it_does_in_production(self):
        import time

        asana.RUN_INLINE = False
        self.asana_on()
        t = self.raise_ticket()
        deadline = time.time() + 5
        while not service.get_ticket(self.root, t['number'])['asana_gid'] and time.time() < deadline:
            time.sleep(0.02)
        service.add_comment(self.ada, t['number'], 'From a worker thread.')
        deadline = time.time() + 5
        while not self.stories() and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(len(self.stories()), 1)


class TestAsanaRequests(TicketCase):
    """The real _request, with the network cut: what is sent, and what a failure says."""

    def setUp(self):
        super().setUp()
        asana._request = self._real_request
        self.asana_on()

    def call(self, response=None, error=None):
        seen = {}

        def fake_open(request, timeout=None):
            seen['request'], seen['timeout'] = request, timeout
            if error:
                raise error
            handle = mock.MagicMock()
            handle.__enter__.return_value.read.return_value = json.dumps(response or {}).encode()
            return handle

        with mock.patch('urllib.request.urlopen', fake_open):
            try:
                result = asana._request('POST', '/tasks/111/subtasks', {'name': 'x'}, '?opt_fields=gid')
            except asana.AsanaError as exc:
                result = exc
        return seen, result

    def test_the_request_is_a_bearer_call_to_the_asana_api_with_a_short_limit(self):
        seen, result = self.call({'data': {'gid': '9'}})
        request = seen['request']
        self.assertEqual(request.full_url, 'https://app.asana.com/api/1.0/tasks/111/subtasks?opt_fields=gid')
        self.assertEqual(request.get_method(), 'POST')
        self.assertEqual(request.get_header('Authorization'), 'Bearer tok-SECRET-123')
        self.assertEqual(json.loads(request.data), {'data': {'name': 'x'}})
        self.assertLessEqual(seen['timeout'], 10)
        self.assertEqual(result, {'data': {'gid': '9'}})

    def test_failures_say_what_to_check_without_the_token_or_asanas_reply(self):
        messages = {}
        for code in (401, 403, 404, 429, 500):
            error = urllib.error.HTTPError('https://app.asana.com/x', code, 'x', {}, None)
            _, result = self.call(error=error)
            self.assertIsInstance(result, asana.AsanaError)
            messages[code] = str(result)
            self.assertNotIn('tok-SECRET', str(result))
        self.assertIn('ASANA_TOKEN', messages[401])
        self.assertIn('ASANA_FIXES_TASK', messages[404])
        self.assertIn('HTTP 500', messages[500])
        _, result = self.call(error=urllib.error.URLError('no route'))
        self.assertEqual(str(result), 'Could not reach Asana.')
        _, result = self.call(error=TimeoutError())
        self.assertEqual(str(result), 'Could not reach Asana.')

    def test_a_reply_without_a_task_id_is_an_error(self):
        asana._request = lambda *args, **kwargs: {'data': {'gid': 'abc'}}
        with self.assertRaises(asana.AsanaError):
            asana.create_subtask({'number': 1001, 'title': 't', 'type': 0, 'type_label': 'x', 'priority': {'label': 'High'}})


class TestAsanaStorage(TicketCase):
    def test_an_older_database_gets_the_two_columns(self):
        path = os.path.join(self.dir, 'old.sqlite3')
        raw = sqlite3.connect(path)
        # The tickets table exactly as it was before the Asana link existed.
        raw.execute('''CREATE TABLE tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
            type INTEGER NOT NULL DEFAULT 0, tool TEXT NOT NULL DEFAULT '', page TEXT NOT NULL DEFAULT '', job_id TEXT,
            reporter_rank INTEGER NOT NULL DEFAULT 2, rank INTEGER NOT NULL DEFAULT 2, status TEXT NOT NULL DEFAULT 'new',
            owner TEXT NOT NULL DEFAULT '', requester TEXT NOT NULL, requester_name TEXT NOT NULL DEFAULT '',
            client TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL, first_response_at TEXT,
            resolved_at TEXT, requester_seen_at TEXT, source TEXT NOT NULL DEFAULT 'live')''')
        raw.execute("INSERT INTO tickets (title, requester, created_at, updated_at) VALUES ('old one', 'ada', 'x', 'x')")
        raw.commit()
        raw.close()
        os.environ['AUTH_DB_PATH'] = path
        with store.connect() as conn:
            columns = {row[1] for row in conn.execute('PRAGMA table_info(tickets)').fetchall()}
            kept = conn.execute('SELECT title, asana_gid FROM tickets').fetchone()
        self.assertTrue({'asana_gid', 'asana_url'} <= columns)
        self.assertEqual((kept['title'], kept['asana_gid']), ('old one', None))  # the old ticket survives, with no link

    def test_a_row_from_a_database_without_the_columns_reads_as_no_link(self):
        self.assertEqual(service._asana_of({'id': 1}), (None, None))
        self.assertEqual(service._asana_of({'asana_gid': '5', 'asana_url': ''}), ('5', None))


class TestPolicy(unittest.TestCase):
    def test_the_route_table(self):
        allowed = policy.roles_allowed
        everyone = policy.EVERYONE
        self.assertEqual(allowed('POST', '/tickets'), everyone)
        self.assertEqual(allowed('GET', '/tickets/mine'), everyone)
        self.assertEqual(allowed('GET', '/tickets/config'), everyone)
        self.assertEqual(allowed('GET', '/tickets/1001'), everyone)
        self.assertEqual(allowed('POST', '/tickets/1001/comments'), everyone)
        self.assertEqual(allowed('POST', '/tickets/1001/seen'), everyone)
        for method, path in (('GET', '/tickets'), ('GET', '/tickets/'), ('GET', '/tickets/stats'),
                             ('GET', '/tickets/owners'), ('PATCH', '/tickets/1001'), ('POST', '/tickets/1001/asana')):
            self.assertEqual(allowed(method, path), policy.ADMIN, (method, path))


class TestSchemaOnPostgres(unittest.TestCase):
    def test_the_postgres_script_lists_the_ticket_tables(self):
        sql = store.schema_sql_postgres()
        self.assertIn('CREATE TABLE IF NOT EXISTS tickets', sql)
        self.assertIn('CREATE TABLE IF NOT EXISTS ticket_events', sql)
        self.assertIn('asana_gid TEXT', sql)
        self.assertIn('asana_url TEXT', sql)
        self.assertIn('BIGSERIAL PRIMARY KEY', sql)
        self.assertNotIn('AUTOINCREMENT', sql)


if __name__ == '__main__':
    unittest.main()
