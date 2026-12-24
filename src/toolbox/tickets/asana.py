"""Asana tasks for tickets.

Each ticket can also become a subtask on the Data Engineering Board, which is connected to Jira, so it reaches Jira
the way the rest of that board does. The tasks hang under two parent tasks:

    SDA Toolbox > Tickets > Fixes                  Something is broken, Results look wrong
    SDA Toolbox > Tickets > Features and requests  Data or access request, Idea or improvement, Question

The Toolbox only needs the ids of those two parent tasks (the last number in a task's Asana address).

Settings
  ASANA_TOKEN           a personal access token. It is read from the environment only: never put it in code or a file
                        that is committed. Without it nothing here runs.
  ASANA_FIXES_TASK      the "Fixes" parent task id
  ASANA_FEATURES_TASK   the "Features and requests" parent task id (when only one of the two is set, it is used
                        for every ticket)
  ASANA_AUTO            1 (default) creates the subtask when a ticket is raised; 0 waits for an administrator to
                        press "Send to Asana" on the ticket
  ASANA_SYNC_STATUS     1 (default) keeps the subtask in step with the ticket afterwards: completed when it is
                        resolved, reopened with it, and the status, priority and due date fields updated
  ASANA_COMMENTS        1 (default) posts every reply on the ticket (the reporter's and the support team's) as a comment
                        on the subtask. Internal notes are never posted. 0 leaves replies in the Toolbox.
  ASANA_ASSIGNEE        who owns new subtasks: me (the default: the owner of the token), an email address or an
                        Asana user id. With a shared service account, set this to a person. "none" leaves them
                        unassigned.
  ASANA_DUE_BUFFER_HOURS  hours added to the priority's fix target to get the due date (default 24)
  ASANA_FIELDS          1 (default) fills the board's Priority, Jira priority, Jira start date and Jira status fields

The subtask is created under its parent and is never added to the board by hand: it inherits the Data Engineering
Board from its parent, which is what lets the Jira integration pick it up. The board's fields are found by name on
the parent task, so no field or option ids are needed in the settings.

What it never does: it never fails the request that caused it (the work runs on a worker thread with an eight-second
limit and a failure becomes an internal note on the ticket), it never logs the token or Asana's replies, and it
never sends the reporter's browser details or anything from an uploaded file. The ticket's own words, its ids and
the reporter's display name go to Asana, a tool the team already works in.

It is one way: the Toolbox tells Asana. Completing a subtask in Asana does not resolve the ticket, and a comment
typed in Asana does not reach the ticket's reporter (reply in the Toolbox for that).
"""
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from toolbox.tickets import config, notify

logger = logging.getLogger(__name__)

API_BASE = 'https://app.asana.com/api/1.0'
TIMEOUT_SECONDS = 8
RUN_INLINE = False  # tests set this so the work happens (and can be captured) before the call returns
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='ticket-asana')

GID = re.compile(r'^\d{1,32}$')
FIX_TYPES = (0, 1)  # config.TYPES: Something is broken, Results look wrong. The rest are features and requests.
NAME_LIMIT = 250
NOTES_LIMIT = 6000
COMMENT_LIMIT = 6000

# The board's fields, by the names the board uses, and the option each ticket value maps to. They are looked up on
# the parent task (so renaming a field or option on the board means changing it here).
FIELD_PRIORITY, FIELD_JIRA_PRIORITY, FIELD_JIRA_START, FIELD_JIRA_STATUS = 'Priority', 'Jira priority', 'Jira start date', 'Jira status'
PRIORITY_OPTIONS = ['Critical', 'High', 'Medium', 'Low']  # by rank: 0 is the most urgent
JIRA_PRIORITY_OPTIONS = ['Highest', 'High', 'Medium', 'Low']
JIRA_STATUS_OPTIONS = {  # by ticket status
    'new': 'Backlog', 'triaged': 'Selected for Development', 'progress': 'In Progress',
    'waiting': 'In Progress', 'resolved': 'Done',
}
CATALOG_SECONDS = 3600
_catalog_cache: dict[str, tuple[float, dict]] = {}
_catalog_lock = threading.Lock()


class AsanaError(Exception):
    """Something Asana refused or could not do. The message is safe to show an administrator: it never holds the
    token or anything Asana sent back."""

    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


def _env(name: str, default: str = '') -> str:
    return (os.environ.get(name) or default).strip()


def _flag(name: str, default: bool) -> bool:
    raw = _env(name)
    return default if not raw else raw.lower() not in ('0', 'false', 'no', 'off')


def token() -> str:
    return _env('ASANA_TOKEN')


def parent_gid(type_: int) -> str:
    """The parent task a ticket of this type goes under, or '' when neither is set up."""
    fixes, features = _env('ASANA_FIXES_TASK'), _env('ASANA_FEATURES_TASK')
    wanted, other = (fixes, features) if type_ in FIX_TYPES else (features, fixes)
    for gid in (wanted, other):
        if GID.match(gid):
            return gid
    return ''


def configured() -> bool:
    return bool(token()) and bool(parent_gid(0) or parent_gid(2))


def automatic() -> bool:
    return _flag('ASANA_AUTO', True)


def sync_status() -> bool:
    return _flag('ASANA_SYNC_STATUS', True)


def fill_fields() -> bool:
    return _flag('ASANA_FIELDS', True)


def comments_on() -> bool:
    return _flag('ASANA_COMMENTS', True)


def assignee() -> str:
    """Who new subtasks are assigned to: `me` unless set; empty string for nobody."""
    value = _env('ASANA_ASSIGNEE', 'me')
    return '' if value.lower() in ('none', 'nobody', 'unassigned') else value


def due_buffer_hours() -> int:
    try:
        return max(0, int(_env('ASANA_DUE_BUFFER_HOURS', '24')))
    except ValueError:
        return 24


def is_asana_url(value: str) -> bool:
    """Only a link on asana.com is kept and shown, so a link in a reply can never point somewhere else."""
    try:
        parts = urllib.parse.urlparse(value)
    except ValueError:
        return False
    host = (parts.hostname or '').lower()
    return parts.scheme == 'https' and (host == 'asana.com' or host.endswith('.asana.com'))


# ------------------------------------------------------------------ what is sent
def task_payload(ticket: dict) -> dict:
    """The subtask for a ticket (the public view of it: no browser details, no internal notes)."""
    tid = f"TK-{ticket['number']}"
    title = ' '.join(str(ticket.get('title') or '').split())
    lines = [
        f'Ticket {tid} from the SDA Toolbox',
        '',
        f"Type: {ticket.get('type_label') or ''}",
        f"Priority: {(ticket.get('priority') or {}).get('label', '')}",
        f"Reported by: {ticket.get('requester_name') or ticket.get('requester') or ''}",
    ]
    if ticket.get('tool'):
        lines.append(f"Tool: {ticket['tool']}")
    if ticket.get('page'):
        lines.append(f"Page: {ticket['page']}")
    if ticket.get('job_id'):
        lines.append(f"Failed job: {ticket['job_id']}")
    link = notify.ticket_url(ticket['number'])
    if link:
        lines.append(f'Open in the Toolbox: {link}')
    if ticket.get('description'):
        lines += ['', str(ticket['description']).strip()]
    lines += ['', 'Resolve the ticket in the Toolbox: this task is completed with it.']
    data: dict = {'name': f'{tid} · {title}'[:NAME_LIMIT], 'notes': '\n'.join(lines)[:NOTES_LIMIT], 'due_on': due_on(ticket)}
    owner = assignee()
    if owner:
        data['assignee'] = owner
    return data


def comment_text(ticket: dict, who: str, from_reporter: bool, body: str) -> str:
    """A reply as an Asana comment. Asana shows the token's owner as the author, so the text says who replied and in
    which role. Only the words of the reply are sent."""
    role = 'the reporter' if from_reporter else 'the support team'
    who = ' '.join(str(who or '').split()) or role
    head = f"Reply from {who} ({role}) on TK-{ticket['number']} in the Toolbox:"
    return f"{head}\n\n{str(body or '').strip()}"[:COMMENT_LIMIT]


def _created_at(ticket: dict) -> datetime:
    try:
        moment = datetime.fromisoformat(str(ticket.get('created_at') or ''))
    except ValueError:
        return datetime.now(timezone.utc)
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def _rank(ticket: dict) -> int:
    levels = config.levels()
    try:
        return min(max(int(ticket.get('rank', 2)), 0), len(levels) - 1)
    except (TypeError, ValueError):
        return 2


def due_on(ticket: dict) -> str:
    """The due date: when the ticket was raised, plus the buffer (24 hours), plus the fix target of its priority in
    the scheme in use (Urgent 8 h, High 24 h, Normal 72 h, Low 168 h). A date, in UTC."""
    hours = due_buffer_hours() + config.levels()[_rank(ticket)]['resolve']
    return (_created_at(ticket) + timedelta(hours=hours)).date().isoformat()


# ------------------------------------------------------------------ talking to Asana
def _http_message(status: int) -> str:
    if status == 401:
        return 'Asana refused the token. Check ASANA_TOKEN: it must be a valid personal access token.'
    if status == 403:
        return "The token's owner cannot add subtasks to that task in Asana."
    if status == 404:
        return 'Asana could not find the parent task. Check ASANA_FIXES_TASK and ASANA_FEATURES_TASK.'
    if status == 429:
        return 'Asana is limiting requests right now. Try again in a minute.'
    return f'Asana answered with HTTP {status}.'


def _request(method: str, path: str, data: Optional[dict] = None, query: str = '') -> dict:
    """One call to the Asana API. Raises AsanaError, whose message holds neither the token nor Asana's reply."""
    body = json.dumps({'data': data}).encode('utf-8') if data is not None else None
    request = urllib.request.Request(
        f'{API_BASE}{path}{query}', data=body, method=method,
        headers={'Authorization': f'Bearer {token()}', 'Accept': 'application/json',
                 'Content-Type': 'application/json', 'User-Agent': 'sda-toolbox-tickets'},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        raise AsanaError(_http_message(exc.code), exc.code) from None
    except (urllib.error.URLError, OSError):
        raise AsanaError('Could not reach Asana.') from None
    try:
        return json.loads(raw.decode('utf-8')) if raw else {}
    except ValueError:
        raise AsanaError('Asana sent a reply the Toolbox could not read.') from None


def _catalog(parent: str) -> dict:
    """The board's fields as the parent task shows them: {field name (lower): {gid, type, options: {name (lower): gid}}}.
    Kept for an hour. Raises AsanaError when Asana cannot be asked."""
    with _catalog_lock:
        cached = _catalog_cache.get(parent)
        if cached and time.monotonic() - cached[0] < CATALOG_SECONDS:
            return cached[1]
    reply = _request('GET', f'/tasks/{parent}', None,
                     '?opt_fields=custom_fields.gid,custom_fields.name,custom_fields.resource_subtype,'
                     'custom_fields.enum_options.gid,custom_fields.enum_options.name,custom_fields.enum_options.enabled')
    task = reply.get('data') if isinstance(reply, dict) else None
    catalog: dict = {}
    for field in (task or {}).get('custom_fields') or []:
        if not isinstance(field, dict) or not field.get('name') or not GID.match(str(field.get('gid') or '')):
            continue
        options = {str(o.get('name', '')).strip().lower(): str(o['gid'])
                   for o in field.get('enum_options') or [] if isinstance(o, dict) and o.get('enabled', True) and GID.match(str(o.get('gid') or ''))}
        catalog[str(field['name']).strip().lower()] = {'gid': str(field['gid']), 'type': field.get('resource_subtype'), 'options': options}
    with _catalog_lock:
        _catalog_cache[parent] = (time.monotonic(), catalog)
    return catalog


def custom_fields_for(catalog: dict, ticket: dict, *, priority: bool, status: bool, start: bool) -> tuple[dict, list[str]]:
    """The board's fields for a ticket: ({field id: value}, what could not be set). A field or option the board
    does not have is left out and reported, never an error."""
    values: dict = {}
    missing: list[str] = []

    def enum(field: str, option: str) -> None:
        entry = catalog.get(field.lower())
        gid = entry['options'].get(option.lower()) if entry and entry.get('type') == 'enum' else None
        if gid:
            values[entry['gid']] = gid
        else:
            missing.append(f'{field} ({option})')

    if priority:
        rank = _rank(ticket)
        enum(FIELD_PRIORITY, PRIORITY_OPTIONS[min(rank, len(PRIORITY_OPTIONS) - 1)])
        enum(FIELD_JIRA_PRIORITY, JIRA_PRIORITY_OPTIONS[min(rank, len(JIRA_PRIORITY_OPTIONS) - 1)])
    if status:
        enum(FIELD_JIRA_STATUS, JIRA_STATUS_OPTIONS.get(str(ticket.get('status')), 'Backlog'))
    if start:
        entry = catalog.get(FIELD_JIRA_START.lower())
        if entry and entry.get('type') == 'date':
            values[entry['gid']] = {'date': _created_at(ticket).date().isoformat()}
        else:
            missing.append(FIELD_JIRA_START)
    return values, missing


def create_subtask(ticket: dict) -> tuple[str, str, list[str]]:
    """Make the subtask, then fill the board's fields. Returns (task id, link, what could not be set). The link is
    '' when Asana did not give one on asana.com. Once the task exists nothing after it raises: a field that cannot
    be set is reported, not an error."""
    parent = parent_gid(ticket['type'])
    if not token() or not parent:
        raise AsanaError('Asana is not set up for tickets.')
    reply = _request('POST', f'/tasks/{parent}/subtasks', task_payload(ticket), '?opt_fields=gid,permalink_url')
    task = reply.get('data') if isinstance(reply, dict) else None
    task = task if isinstance(task, dict) else {}
    gid = str(task.get('gid') or '')
    if not GID.match(gid):
        raise AsanaError('Asana did not say which task it made.')
    url = str(task.get('permalink_url') or '')
    problems: list[str] = []
    if fill_fields():
        try:
            values, missing = custom_fields_for(_catalog(parent), ticket, priority=True, status=True, start=True)
            if values:
                _request('PUT', f'/tasks/{gid}', {'custom_fields': values})
            if missing:
                problems.append(', '.join(missing) + ' (not on the board)')
        except AsanaError as exc:
            problems.append(f'the board fields ({exc})')
    return gid, (url if is_asana_url(url) else ''), problems


def update_task(gid: str, ticket: dict, *, status_changed: bool, rank_changed: bool, done: Optional[bool]) -> list[str]:
    """Bring the subtask in step with its ticket: complete or reopen it, and update the status and priority fields
    and the due date that changed. Returns what could not be set; raises AsanaError when Asana refuses the change."""
    if not GID.match(gid or ''):
        raise AsanaError('The ticket has no valid Asana task id.')
    data: dict = {}
    problems: list[str] = []
    if done is not None:
        data['completed'] = bool(done)
    if rank_changed:
        data['due_on'] = due_on(ticket)
    if fill_fields() and (status_changed or rank_changed):
        parent = parent_gid(ticket['type'])
        try:
            values, missing = custom_fields_for(_catalog(parent), ticket, priority=rank_changed, status=status_changed, start=False)
            if values:
                data['custom_fields'] = values
            if missing:
                problems.append(', '.join(missing) + ' (not on the board)')
        except AsanaError as exc:
            problems.append(f'the board fields ({exc})')
    if data:
        _request('PUT', f'/tasks/{gid}', data)
    return problems


def add_comment(gid: str, text: str) -> None:
    """Post a comment (a story) on the subtask. Raises AsanaError when Asana refuses it."""
    if not GID.match(gid or ''):
        raise AsanaError('The ticket has no valid Asana task id.')
    if not text.strip():
        return
    _request('POST', f'/tasks/{gid}/stories', {'text': text})


# ------------------------------------------------------------------ run in the background
def _run(job: Callable[[], None]) -> None:
    def guarded() -> None:
        try:
            job()
        except Exception as exc:  # noqa: BLE001  (a worker's failure is logged, never raised into a request)
            logger.warning('tickets: Asana work failed: %s', type(exc).__name__)

    if RUN_INLINE:
        guarded()
    else:
        _executor.submit(guarded)


def ticket_created(ticket: dict, on_result: Callable[[bool, str, str, str], None]) -> bool:
    """Make the subtask for a new ticket, unless Asana is off or ASANA_AUTO is 0. `on_result(ok, gid, url, message)`
    is called when it is done: `message` is why it failed, or (when ok) what could not be set. Returns whether the
    work was started."""
    if not (configured() and automatic()):
        return False

    def job() -> None:
        try:
            gid, url, problems = create_subtask(ticket)
        except AsanaError as exc:
            logger.warning('tickets: Asana subtask not created: %s', exc)
            on_result(False, '', '', str(exc))
        else:
            on_result(True, gid, url, '; '.join(problems))

    _run(job)
    return True


def ticket_updated(gid: str, ticket: dict, *, status_changed: bool, rank_changed: bool, done: Optional[bool],
                   on_problem: Callable[[str], None]) -> bool:
    """Bring the subtask in step with a changed ticket, unless Asana is off or ASANA_SYNC_STATUS is 0."""
    if not (gid and configured() and sync_status()) or not (status_changed or rank_changed or done is not None):
        return False

    def job() -> None:
        try:
            problems = update_task(gid, ticket, status_changed=status_changed, rank_changed=rank_changed, done=done)
        except AsanaError as exc:
            logger.warning('tickets: Asana subtask not updated: %s', exc)
            on_problem(f'Could not update the Asana task: {exc}')
        else:
            if problems:
                on_problem('Updated the Asana task, but could not set ' + '; '.join(problems))

    _run(job)
    return True


def reply_posted(gid: str, ticket: dict, replies: list[tuple[str, bool, str]], on_problem: Callable[[str], None]) -> bool:
    """Post replies on the ticket's subtask, in order, unless Asana is off or ASANA_COMMENTS is 0. Each reply is
    (who, from_reporter, body). One that Asana refuses is reported through `on_problem` and does not stop the next.
    Returns whether the work was started."""
    if not (gid and replies and configured() and comments_on()):
        return False

    def job() -> None:
        failed = 0
        reason = ''
        for who, from_reporter, body in replies:
            try:
                add_comment(gid, comment_text(ticket, who, from_reporter, body))
            except AsanaError as exc:
                failed += 1
                reason = str(exc)
                logger.warning('tickets: Asana comment not posted: %s', exc)
        if failed:
            many = f'{failed} replies' if failed > 1 else 'a reply'
            on_problem(f'Could not post {many} to the Asana task: {reason}')

    _run(job)
    return True
