"""Slack posts for tickets.

There is no email here: only a Slack incoming webhook. It is TICKET_WEBHOOK_URL when set, otherwise the same
ALERT_WEBHOOK_URL the reliability alerts use (so the tickets can land in their own channel, or in the same one).
A webhook posts to the channel it was made for, so the channel is chosen when the webhook is created in Slack.

Settings
  TICKET_WEBHOOK_URL     where tickets are posted (falls back to ALERT_WEBHOOK_URL)
  TICKET_SLACK_STATUS    1 (default) also posts status, owner, priority and reply changes; 0 posts new tickets only
  TICKET_SLACK_HERE      1 (default) adds @here to the top priority only; 0 never does
  PUBLIC_BASE_URL        the address people use for the Toolbox; gives each post an "Open in Toolbox" button

A post never fails the request that caused it: it runs on a worker thread, waits three seconds at most, and a
failure is only logged. What goes out is the ticket's own words and ids. Nothing from an uploaded file does.
"""
import json
import logging
import os
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Optional

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 3
RUN_INLINE = False  # tests set this so a post happens (and can be captured) before the call returns
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='ticket-slack')

# The colour bar down the left of a post: one per rank, green once resolved.
RANK_COLOURS = {0: '#d03b3b', 1: '#eb6834', 2: '#2a78d6', 3: '#c3c2b7'}
RESOLVED_COLOUR = '#1baf7a'


def _env(name: str, default: str = '') -> str:
    return (os.environ.get(name) or default).strip()


def _flag(name: str, default: bool) -> bool:
    raw = _env(name)
    if not raw:
        return default
    return raw.lower() not in ('0', 'false', 'no', 'off')


def webhook_url() -> str:
    return _env('TICKET_WEBHOOK_URL') or _env('ALERT_WEBHOOK_URL')


def configured() -> bool:
    return bool(webhook_url())


def esc(value: Any) -> str:
    """Slack's mrkdwn reads & < > as markup (and <!channel> as a mass mention), so they are escaped."""
    return str(value if value is not None else '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def _clip(value: str, limit: int) -> str:
    value = ' '.join(str(value or '').split())
    return value if len(value) <= limit else value[:limit - 1] + '…'


def ticket_url(number: int) -> Optional[str]:
    base = _env('PUBLIC_BASE_URL').rstrip('/')
    return f'{base}/?ticket={number}' if base else None


def _button(number: int, label: str) -> list[dict]:
    url = ticket_url(number)
    if not url:
        return []
    return [{'type': 'actions', 'elements': [{'type': 'button', 'text': {'type': 'plain_text', 'text': label}, 'url': url}]}]


# ------------------------------------------------------------------ what is posted
def _created_message(ticket: dict) -> tuple[str, dict]:
    mention = '<!here> ' if _flag('TICKET_SLACK_HERE', True) and ticket['rank'] == 0 else ''
    tid = f"TK-{ticket['number']}"
    plain = f"{mention.replace('<!here>', '@here')}New ticket {tid} from {ticket['requester_name']}: {ticket['title']} [{ticket['priority']['label']}]"
    fields = [
        ('Priority', ticket['priority']['label']),
        ('Type', ticket['type_label']),
        ('Tool', ticket['tool'] or '—'),
        ('Failed job' if ticket.get('job_id') else 'Page', ticket.get('job_id') or ticket.get('page') or '—'),
    ]
    blocks: list[dict] = [
        {'type': 'section', 'text': {'type': 'mrkdwn', 'text': f"{mention}New ticket raised by *{esc(ticket['requester_name'] or 'someone')}*"}},
        {'type': 'section', 'text': {'type': 'mrkdwn', 'text': f"*{tid} · {esc(_clip(ticket['title'], 120))}*"}},
        {'type': 'section', 'fields': [{'type': 'mrkdwn', 'text': f'*{label}*\n{esc(_clip(value, 80))}'} for label, value in fields]},
    ]
    if ticket.get('description'):
        blocks.append({'type': 'section', 'text': {'type': 'mrkdwn', 'text': esc(_clip(ticket['description'], 300))}})
    blocks += _button(ticket['number'], 'Open in Toolbox')
    return plain, {'color': RANK_COLOURS.get(ticket['rank'], RANK_COLOURS[3]), 'blocks': blocks}


def _changed_message(ticket: dict, text: str, mention: bool) -> tuple[str, dict]:
    tid = f"TK-{ticket['number']}"
    lead = '<!here> ' if mention and _flag('TICKET_SLACK_HERE', True) and ticket['rank'] == 0 else ''
    plain = f"{lead.replace('<!here>', '@here')}{tid} {text} · {ticket['title']}"
    blocks: list[dict] = [
        {'type': 'section', 'text': {'type': 'mrkdwn', 'text': f"{lead}*{tid}* {esc(text)} · {esc(_clip(ticket['title'], 100))}"}},
        *_button(ticket['number'], 'Open ticket'),
    ]
    colour = RESOLVED_COLOUR if ticket['status'] == 'resolved' else RANK_COLOURS.get(ticket['rank'], RANK_COLOURS[3])
    return plain, {'color': colour, 'blocks': blocks}


def _payload(plain: str, attachment: dict) -> dict:
    """Slack gets cards. Teams and Discord webhooks get the plain line, in the shape the alerts already use."""
    fmt = _env('ALERT_WEBHOOK_FORMAT', 'text').lower()
    if fmt == 'discord':
        return {'content': plain}
    if fmt == 'teams_workflow':  # the same adaptive-card envelope the reliability alerts use
        return {
            'type': 'message',
            'attachments': [{
                'contentType': 'application/vnd.microsoft.card.adaptive',
                'contentUrl': None,
                'content': {
                    '$schema': 'http://adaptivecards.io/schemas/adaptive-card.json',
                    'type': 'AdaptiveCard',
                    'version': '1.4',
                    'body': [{'type': 'TextBlock', 'text': plain, 'wrap': True}],
                },
            }],
        }
    return {'text': plain, 'attachments': [attachment]}


def _post(body: dict) -> None:
    def send(data: dict) -> None:
        request = urllib.request.Request(
            webhook_url(), data=json.dumps(data).encode('utf-8'), headers={'Content-Type': 'application/json'}, method='POST',
        )
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            response.read()

    try:
        send(body)
    except urllib.error.HTTPError as exc:
        # A webhook that refuses cards still takes a line of text.
        if exc.code == 400 and 'attachments' in body:
            try:
                send({'text': body['text']})
                return
            except Exception as retry:  # noqa: BLE001
                logger.warning('tickets: Slack post failed: %s', type(retry).__name__)
                return
        logger.warning('tickets: Slack post failed: HTTP %s', exc.code)
    except Exception as exc:  # noqa: BLE001  (a notification never breaks a request)
        logger.warning('tickets: Slack post failed: %s', type(exc).__name__)


def _dispatch(plain: str, attachment: dict) -> bool:
    if not configured():
        return False
    body = _payload(plain, attachment)
    if RUN_INLINE:
        _post(body)
    else:
        _executor.submit(_post, body)
    return True


# ------------------------------------------------------------------ called by the service
def ticket_created(ticket: dict) -> bool:
    return _dispatch(*_created_message(ticket))


def ticket_changed(ticket: dict, text: str, mention: bool = False) -> bool:
    """A status, owner, priority or reply change. Skipped when TICKET_SLACK_STATUS is off."""
    if not _flag('TICKET_SLACK_STATUS', True):
        return False
    return _dispatch(*_changed_message(ticket, text, mention))
