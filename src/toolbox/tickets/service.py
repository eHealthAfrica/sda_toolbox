"""Ticket rules and storage.

Who may do what, enforced here and not only by the route table, because "my own tickets" is a question about the
ticket, not about the path:

  anyone signed in   raise a ticket; see, and comment on, their own; mark their own as read
  admin              see every ticket; change status, owner and priority; reply, or leave an internal note
  manager, analyst   nothing beyond "anyone signed in" (the Reliability page is not a ticket queue)

A ticket the person may not see answers "not found", the same as one that does not exist.
Priority is stored as a rank (0 = most urgent); the label comes from the scheme in use (see config.py).
Tickets of the sandbox and of the live app are kept apart by `source`, as sessions are.
A ticket can also have an Asana subtask (see asana.py). It is made in the background, and its link is kept on the
ticket for administrators only. Every reply on a ticket (the reporter's and the support team's, not an internal
note) is also posted as a comment on that subtask; replies sent before the subtask existed are posted when it is made.
"""
import re
import threading
from datetime import datetime, timedelta, timezone
from typing import Optional

from toolbox.auth import store
from toolbox.auth.service import AuthError
from toolbox.tickets import asana, config, notify

NUMBER_BASE = 1000  # ticket 1 is shown as TK-1001
JOB_ID_PATTERN = re.compile(r'^[A-Za-z0-9_.:-]{1,80}$')
_ASANA_ACTOR = {'username': 'system', 'name': 'Asana'}
# Tickets whose Asana subtask is being made right now, so the button and the automatic work cannot both make one.
_asana_inflight: set[int] = set()
_asana_lock = threading.Lock()


# ------------------------------------------------------------------ small helpers
def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    # Fixed width, so comparing two of them as text orders them correctly.
    return moment.astimezone(timezone.utc).isoformat(timespec='microseconds')


def _parse(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _id_of(number) -> int:
    try:
        value = int(number) - NUMBER_BASE
    except (TypeError, ValueError):
        raise AuthError(404, 'Ticket not found.')
    if value < 1:
        raise AuthError(404, 'Ticket not found.')
    return value


def _clean(value, limit: int, field: str, required: bool = False) -> str:
    text = ' '.join(str(value or '').split()) if limit <= 200 else str(value or '').strip()
    if required and not text:
        raise AuthError(422, f'Please fill in the {field}.')
    if len(text) > limit:
        raise AuthError(422, f'The {field} is too long (at most {limit} characters).')
    return text


def _is_admin(user: dict) -> bool:
    return user.get('role') == 'admin'


def _reject_system(user: dict) -> None:
    # The canary (a scripted health check) is not a person and has nobody to reply to.
    if user.get('id') == 'canary' or user.get('username') in ('canary', 'cli', 'bootstrap', 'system'):
        raise AuthError(403, 'This account cannot raise tickets.')


def _asana_of(row) -> tuple[Optional[str], Optional[str]]:
    """The Asana id and link of a ticket row. A database that has not had the two columns added yet answers none."""
    try:
        keys = row.keys()
    except AttributeError:
        return None, None
    return (row['asana_gid'] if 'asana_gid' in keys else None) or None, (row['asana_url'] if 'asana_url' in keys else None) or None


def _level(rank: int) -> dict:
    levels = config.levels()
    return levels[min(max(int(rank), 0), len(levels) - 1)]


def _owner_label(owner: str) -> str:
    return owner or 'Unassigned'


# ------------------------------------------------------------------ rows to the shapes the API returns
def _due(row, now: datetime) -> Optional[dict]:
    """The next deadline: a first reply while nobody has answered, then a fix."""
    if row['status'] == 'resolved':
        return None
    created = _parse(row['created_at'])
    if not created:
        return None
    level = _level(row['rank'])
    replying = not row['first_response_at']
    hours = level['respond'] if replying else level['resolve']
    due_at = created + timedelta(hours=hours)
    return {'kind': 'Reply' if replying else 'Fix', 'due_at': _iso(due_at),
            'remaining_minutes': round((due_at - now).total_seconds() / 60)}


def _public(row, now: datetime, admin: bool, unread: bool = False) -> dict:
    out = {
        'number': NUMBER_BASE + int(row['id']),
        'title': row['title'],
        'description': row['description'],
        'type': row['type'],
        'type_label': config.TYPES[row['type']] if 0 <= row['type'] < len(config.TYPES) else '',
        'tool': row['tool'],
        'page': row['page'],
        'job_id': row['job_id'],
        'rank': row['rank'],
        'priority': _level(row['rank']),
        'reporter_rank': row['reporter_rank'],
        'reporter_priority': _level(row['reporter_rank']),
        'status': row['status'],
        'status_label': config.STATUSES.get(row['status'], row['status']),
        'owner': row['owner'],
        'owner_label': _owner_label(row['owner']),
        'requester': row['requester'],
        'requester_name': row['requester_name'],
        'created_at': row['created_at'],
        'updated_at': row['updated_at'],
        'resolved_at': row['resolved_at'],
        'due': _due(row, now),
        'unread': unread,
    }
    if admin:
        out['client'] = row['client']
        out['first_response_at'] = row['first_response_at']
        out['asana_gid'], out['asana_url'] = _asana_of(row)
    return out


def _event_view(event, ticket_row, admin: bool) -> dict:
    """One line of the activity. The reporter sees 'the support team', not which admin did it."""
    actor_is_requester = event['actor'] == ticket_row['requester']
    who = event['actor_name'] or event['actor']
    if not admin:
        # Only the reporter can open their ticket, so "their" actions are "you", and an admin is "the team".
        who = 'You' if actor_is_requester else 'The support team'
    kind, body = event['kind'], event['body']
    if kind == 'created':
        text = ('You raised this ticket' if who == 'You' else f'Raised by {who}') + (
            f' from failed job {ticket_row["job_id"]}' if ticket_row['job_id'] else '')
    elif kind == 'status':
        old, new = (body.split('>', 1) + [''])[:2]
        text = f'{who} moved the status from {config.STATUSES.get(old, old)} to {config.STATUSES.get(new, new)}'
    elif kind == 'owner':
        old, new = (body.split('>', 1) + [''])[:2]
        text = f'{who} changed the owner from {_owner_label(old)} to {_owner_label(new)}'
    elif kind == 'priority':
        old, new = (body.split('>', 1) + ['2'])[:2]
        text = f'{who} changed the priority from {_level(int(old or 2))["label"]} to {_level(int(new or 2))["label"]}'
    else:  # comment, note
        text = body
    return {'at': event['at'], 'kind': kind, 'who': who, 'text': text,
            'internal': bool(event['internal']), 'mine': actor_is_requester}


def _add_event(conn, ticket_id: int, kind: str, actor: dict, body: str = '', internal: bool = False) -> None:
    conn.execute(
        'INSERT INTO ticket_events (ticket_id, at, kind, actor, actor_name, body, internal) VALUES (?, ?, ?, ?, ?, ?, ?)',
        (ticket_id, _iso(_now()), kind, actor.get('username', ''), actor.get('name') or actor.get('username', ''), body, 1 if internal else 0),
    )


def _row(conn, ticket_id: int):
    row = conn.execute('SELECT * FROM tickets WHERE id = ? AND source = ?', (ticket_id, store.app_source())).fetchone()
    if row is None:
        raise AuthError(404, 'Ticket not found.')
    return row


def _visible_row(conn, number, user: dict):
    row = _row(conn, _id_of(number))
    if not _is_admin(user) and row['requester'] != user.get('username'):
        raise AuthError(404, 'Ticket not found.')
    return row


_UNREAD_SQL = (
    'EXISTS (SELECT 1 FROM ticket_events e WHERE e.ticket_id = t.id AND e.internal = 0 AND e.actor <> t.requester '
    "AND e.at > COALESCE(t.requester_seen_at, t.created_at))"
)


# ------------------------------------------------------------------ Asana
def _note_asana(ticket_id: int, text: str, actor: Optional[dict] = None) -> None:
    """A line in the ticket's activity that only administrators see. It never counts as a reply to the reporter."""
    with store.connect() as conn:
        _add_event(conn, ticket_id, 'note', actor or _ASANA_ACTOR, text, internal=True)


def _public_replies(conn, ticket_id: int, requester: str) -> list[tuple[str, bool, str]]:
    """The replies a reporter can see, oldest first, as (who, from the reporter, text). Internal notes, status changes
    and the like are not replies."""
    rows = conn.execute(
        "SELECT actor, actor_name, body FROM ticket_events WHERE ticket_id = ? AND kind = 'comment' AND internal = 0 "
        'ORDER BY at, id', (ticket_id,)).fetchall()
    return [(r['actor_name'] or r['actor'], r['actor'] == requester, r['body']) for r in rows]


def _save_asana(ticket_id: int, gid: str, url: str, actor: Optional[dict] = None, problems: str = '') -> None:
    """Keep the link, and say in the activity what was made and anything on the board that could not be filled. Replies
    already sent on the ticket (the subtask did not exist yet) are posted on it now."""
    with store.connect() as conn:
        conn.execute('UPDATE tickets SET asana_gid = ?, asana_url = ? WHERE id = ?', (gid, url or None, ticket_id))
        _add_event(conn, ticket_id, 'note', actor or _ASANA_ACTOR,
                   'Asana task created' + (f': {url}' if url else '') + (f'. Could not set {problems}' if problems else ''),
                   internal=True)
        row = _row(conn, ticket_id)
        earlier = _public_replies(conn, ticket_id, row['requester'])
        public = _public(row, _now(), admin=False)
    if earlier:
        asana.reply_posted(gid, public, earlier, lambda message: _note_asana(ticket_id, message))


def _start_asana(ticket_id: int, public: dict) -> None:
    """Make the ticket's Asana subtask in the background (when Asana is set up and ASANA_AUTO is on)."""
    def finished(ok: bool, gid: str, url: str, message: str) -> None:
        try:
            if ok:
                _save_asana(ticket_id, gid, url, problems=message)
            else:
                _note_asana(ticket_id, f'Could not create the Asana task: {message}')
        finally:
            with _asana_lock:
                _asana_inflight.discard(ticket_id)

    with _asana_lock:
        _asana_inflight.add(ticket_id)
    started = False
    try:
        started = asana.ticket_created(public, finished)
    finally:
        if not started:
            with _asana_lock:
                _asana_inflight.discard(ticket_id)


def send_to_asana(actor: dict, number) -> dict:
    """The "Send to Asana" button (administrators): make the subtask now. A ticket that has one is left alone, so
    pressing it twice never makes a second."""
    if not _is_admin(actor):
        raise AuthError(403, 'Only an administrator can send a ticket to Asana.')
    if not asana.configured():
        raise AuthError(409, 'Asana is not set up. Set ASANA_TOKEN and the two parent task ids in the server settings, '
                             'then restart the backend.', code='asana_not_configured')
    now = _now()
    with store.connect() as conn:
        row = _row(conn, _id_of(number))
        ticket_id = row['id']
        already = _asana_of(row)[0]
        public = _public(row, now, admin=False)
    if already:
        return get_ticket(actor, number)
    with _asana_lock:
        if ticket_id in _asana_inflight:
            raise AuthError(409, 'The Asana task for this ticket is being made. Try again in a moment.', code='asana_busy')
        _asana_inflight.add(ticket_id)
    try:
        try:
            gid, url, problems = asana.create_subtask(public)
        except asana.AsanaError as exc:
            _note_asana(ticket_id, f'Could not create the Asana task: {exc}', actor)
            raise AuthError(502, str(exc), code='asana_failed') from None
        _save_asana(ticket_id, gid, url, actor, '; '.join(problems))
    finally:
        with _asana_lock:
            _asana_inflight.discard(ticket_id)
    return get_ticket(actor, number)


# ------------------------------------------------------------------ the public functions
def create_ticket(user: dict, *, title, description='', type_=0, tool='', page='', job_id=None, rank=2,
                  client='') -> dict:
    _reject_system(user)
    title = _clean(title, config.LIMITS['title'], 'summary', required=True)
    description = _clean(description, config.LIMITS['description'], 'description')
    tool = _clean(tool, config.LIMITS['tool'], 'tool')
    page = _clean(page, config.LIMITS['page'], 'page')
    client = _clean(client, config.LIMITS['client'], 'browser details')
    if not isinstance(type_, int) or isinstance(type_, bool) or not 0 <= type_ < len(config.TYPES):
        raise AuthError(422, 'Please choose what kind of ticket this is.')
    if not isinstance(rank, int) or isinstance(rank, bool) or not 0 <= rank < len(config.levels()):
        raise AuthError(422, 'Please choose how much this affects your work.')
    job_id = (str(job_id).strip() if job_id else None) or None
    if job_id and not JOB_ID_PATTERN.match(job_id):
        raise AuthError(422, 'That job id does not look right.')

    now = _now()
    with store.connect() as conn:
        recent = conn.execute(
            'SELECT COUNT(*) AS n FROM tickets WHERE requester = ? AND source = ? AND created_at > ?',
            (user['username'], store.app_source(), _iso(now - timedelta(hours=1))),
        ).fetchone()['n']
        if recent >= config.max_per_hour():
            raise AuthError(429, f'You have raised {recent} tickets in the last hour. Please wait a little, or add '
                                 'a comment to one of your open tickets.', code='ticket_rate_limited')
        ticket_id = store.insert_id(
            conn,
            'INSERT INTO tickets (title, description, type, tool, page, job_id, reporter_rank, rank, status, owner, '
            'requester, requester_name, client, created_at, updated_at, source) '
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'new', '', ?, ?, ?, ?, ?, ?)",
            (title, description, type_, tool, page, job_id, rank, rank, user['username'],
             user.get('name') or user['username'], client, _iso(now), _iso(now), store.app_source()),
        )
        _add_event(conn, ticket_id, 'created', user)
        row = _row(conn, ticket_id)
        ticket = _public(row, now, admin=_is_admin(user))
    public = _public(row, now, admin=False)
    notify.ticket_created(public)
    _start_asana(ticket_id, public)
    return ticket


def my_tickets(user: dict) -> dict:
    _reject_system(user)
    now = _now()
    with store.connect() as conn:
        rows = conn.execute(
            f'SELECT t.*, {_UNREAD_SQL} AS unread FROM tickets t WHERE t.requester = ? AND t.source = ? '
            "ORDER BY CASE WHEN t.status = 'resolved' THEN 1 ELSE 0 END, t.created_at DESC",
            (user['username'], store.app_source()),
        ).fetchall()
    tickets = [_public(row, now, admin=False, unread=bool(row['unread'])) for row in rows]
    return {'tickets': tickets, 'open': sum(1 for t in tickets if t['status'] != 'resolved'),
            'unread': sum(1 for t in tickets if t['unread'])}


def list_tickets(*, status: str = 'open', rank: Optional[int] = None, tool: Optional[str] = None,
                 search: Optional[str] = None, limit: int = 300) -> list[dict]:
    """Every ticket, for the admin queue. `status` is 'open' (the default), 'all', or one status."""
    clauses, params = ['source = ?'], [store.app_source()]
    if status == 'open':
        clauses.append("status <> 'resolved'")
    elif status in config.STATUSES:
        clauses.append('status = ?')
        params.append(status)
    elif status != 'all':
        raise AuthError(422, 'Unknown status.')
    if rank is not None:
        clauses.append('rank = ?')
        params.append(int(rank))
    if tool:
        clauses.append('tool = ?')
        params.append(tool)
    if search and search.strip():
        needle = search.strip().lower()
        digits = re.sub(r'^tk-?', '', needle)
        like = f'%{needle}%'
        clauses.append('(lower(title) LIKE ? OR lower(requester_name) LIKE ? OR lower(tool) LIKE ? OR id = ?)')
        params += [like, like, like, int(digits) - NUMBER_BASE if digits.isdigit() else -1]
    now = _now()
    with store.connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM tickets WHERE {' AND '.join(clauses)} "
            "ORDER BY CASE WHEN status = 'resolved' THEN 1 ELSE 0 END, rank, created_at DESC LIMIT ?",
            (*params, max(1, min(int(limit), 1000))),
        ).fetchall()
    return [_public(row, now, admin=True) for row in rows]


def tool_names() -> list[str]:
    """The tools tickets have been raised about, for the queue's filter."""
    with store.connect() as conn:
        rows = conn.execute("SELECT DISTINCT tool FROM tickets WHERE source = ? AND tool <> '' ORDER BY tool",
                            (store.app_source(),)).fetchall()
    return [row['tool'] for row in rows]


def stats() -> dict:
    now = _now()
    with store.connect() as conn:
        rows = conn.execute('SELECT * FROM tickets WHERE source = ?', (store.app_source(),)).fetchall()
    open_rows = [row for row in rows if row['status'] != 'resolved']
    overdue = 0
    for row in open_rows:
        due = _due(row, now)
        if due and due['remaining_minutes'] < 0:
            overdue += 1
    return {'open': len(open_rows), 'overdue': overdue, 'unassigned': sum(1 for row in open_rows if not row['owner']),
            'resolved': len(rows) - len(open_rows), 'new': sum(1 for row in open_rows if row['status'] == 'new')}


def owners() -> list[str]:
    """Who a ticket can be given to: the teams, then every active admin or manager by name."""
    with store.connect() as conn:
        rows = conn.execute(
            "SELECT name FROM users WHERE is_active = 1 AND role IN ('admin', 'manager') ORDER BY lower(name)").fetchall()
    people = [row['name'] for row in rows if row['name']]
    seen, out = set(), []
    for name in [*config.teams(), *people]:
        if name.lower() not in seen:
            seen.add(name.lower())
            out.append(name)
    return out


def get_ticket(user: dict, number) -> dict:
    admin = _is_admin(user)
    now = _now()
    with store.connect() as conn:
        row = _visible_row(conn, number, user)
        events = conn.execute('SELECT * FROM ticket_events WHERE ticket_id = ? ORDER BY at, id', (row['id'],)).fetchall()
        unread = False
        if not admin:
            unread = bool(conn.execute(
                f'SELECT {_UNREAD_SQL} AS unread FROM tickets t WHERE t.id = ?', (row['id'],)).fetchone()['unread'])
    ticket = _public(row, now, admin=admin, unread=unread)
    ticket['events'] = [_event_view(e, row, admin) for e in events if admin or not e['internal']]
    return ticket


def mark_seen(user: dict, number) -> None:
    """The reporter has looked: the 'new reply' dot goes away."""
    with store.connect() as conn:
        row = _visible_row(conn, number, user)
        if row['requester'] == user.get('username'):
            conn.execute('UPDATE tickets SET requester_seen_at = ? WHERE id = ?', (_iso(_now()), row['id']))


def update_ticket(number, actor: dict, *, status: Optional[str] = None, owner: Optional[str] = None,
                  rank: Optional[int] = None) -> dict:
    """Admin triage. Each change is one line of activity and, unless Slack status posts are off, one Slack post."""
    if not _is_admin(actor):
        raise AuthError(403, 'Only an administrator can change a ticket.')
    if status is not None and status not in config.STATUSES:
        raise AuthError(422, 'Unknown status.')
    if rank is not None and (not isinstance(rank, int) or isinstance(rank, bool) or not 0 <= rank < len(config.levels())):
        raise AuthError(422, 'Unknown priority.')
    if owner is not None:
        owner = _clean(owner, 80, 'owner')

    posts: list[tuple[str, bool]] = []
    asana_done: Optional[bool] = None  # set when the status change should complete or reopen the Asana subtask
    asana_status = asana_rank = False  # what changed that the Asana subtask shows
    now = _now()
    allowed = {name.lower() for name in owners()} if owner else set()
    with store.connect() as conn:
        row = _row(conn, _id_of(number))
        if owner and owner != row['owner'] and owner.lower() not in allowed:
            raise AuthError(422, 'Choose an owner from the list.')
        ticket_id, sets, values = row['id'], [], []

        if status is not None and status != row['status']:
            sets.append('status = ?'); values.append(status)
            if status == 'resolved':
                sets.append('resolved_at = ?'); values.append(_iso(now))
            elif row['status'] == 'resolved':
                sets.append('resolved_at = NULL')
            if not row['first_response_at']:
                sets.append('first_response_at = ?'); values.append(_iso(now))
            _add_event(conn, ticket_id, 'status', actor, f"{row['status']}>{status}")
            asana_status = True
            if status == 'resolved' or row['status'] == 'resolved':
                asana_done = status == 'resolved'
            if status == 'resolved':
                text = 'was resolved'
            elif row['status'] == 'resolved':
                text = 'was reopened'
            else:
                text = f'moved to {config.STATUSES[status]} by an admin'
            posts.append((text, False))
        if owner is not None and owner != row['owner']:
            sets.append('owner = ?'); values.append(owner)
            if not row['first_response_at'] and 'first_response_at = ?' not in sets:
                sets.append('first_response_at = ?'); values.append(_iso(now))
            _add_event(conn, ticket_id, 'owner', actor, f"{row['owner']}>{owner}")
            posts.append((f'is now owned by {owner}' if owner else 'has no owner now', False))
        if rank is not None and rank != row['rank']:
            asana_rank = True
            sets.append('rank = ?'); values.append(rank)
            _add_event(conn, ticket_id, 'priority', actor, f"{row['rank']}>{rank}")
            posts.append((f"priority changed from {_level(row['rank'])['label']} to {_level(rank)['label']}", True))
        if sets:
            sets.append('updated_at = ?'); values.append(_iso(now))
            conn.execute(f"UPDATE tickets SET {', '.join(sets)} WHERE id = ?", (*values, ticket_id))
        row = _row(conn, ticket_id)
        events = conn.execute('SELECT * FROM ticket_events WHERE ticket_id = ? ORDER BY at, id', (ticket_id,)).fetchall()
    public = _public(row, now, admin=True)
    for text, mention in posts:
        notify.ticket_changed(_public(row, now, admin=False), text, mention=mention)
    asana_gid = _asana_of(row)[0]
    if asana_gid and (asana_status or asana_rank):
        asana.ticket_updated(
            asana_gid, _public(row, now, admin=False), status_changed=asana_status, rank_changed=asana_rank,
            done=asana_done, on_problem=lambda message: _note_asana(ticket_id, message))
    public['events'] = [_event_view(e, row, True) for e in events]
    return public


def add_comment(user: dict, number, body, internal: bool = False) -> dict:
    _reject_system(user)
    body = _clean(body, config.LIMITS['comment'], 'comment', required=True)
    admin = _is_admin(user)
    if internal and not admin:
        raise AuthError(403, 'Only an administrator can leave an internal note.')
    now = _now()
    post: Optional[str] = None
    with store.connect() as conn:
        row = _visible_row(conn, number, user)
        if row['status'] == 'resolved' and not admin:
            raise AuthError(409, 'This ticket is closed. Raise a new ticket and mention this one if the problem is back.')
        by_requester = row['requester'] == user.get('username')
        sets, values = ['updated_at = ?'], [_iso(now)]
        _add_event(conn, row['id'], 'note' if internal else 'comment', user, body, internal=internal)
        if by_requester:
            sets.append('requester_seen_at = ?'); values.append(_iso(now))
            if row['status'] == 'waiting':
                sets.append("status = 'triaged'")
                _add_event(conn, row['id'], 'status', user, 'waiting>triaged')
            post = f"has a new reply from {row['requester_name']}"
        elif admin and not internal and not row['first_response_at']:
            sets.append('first_response_at = ?'); values.append(_iso(now))
        conn.execute(f"UPDATE tickets SET {', '.join(sets)} WHERE id = ?", (*values, row['id']))
        row = _row(conn, row['id'])
    if post:
        notify.ticket_changed(_public(row, now, admin=False), post)
    asana_gid = _asana_of(row)[0]
    if asana_gid and not internal:
        # The reply also goes on the Asana task, said as who wrote it (Asana shows the token's owner as the author).
        asana.reply_posted(
            asana_gid, _public(row, now, admin=False),
            [(user.get('name') or user.get('username', ''), row['requester'] == user.get('username'), body)],
            lambda message: _note_asana(row['id'], message))
    return get_ticket(user, number)
