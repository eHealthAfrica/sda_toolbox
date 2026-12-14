"""What a ticket can be: its type, its status and how urgent it is.

Priority is stored as a rank, 0 (most urgent) to 3, never as a label. The labels come from the scheme in use, so
the scheme can be changed later (TICKET_PRIORITY_SCHEME) without touching a single stored ticket.
"""
import os

# Each level: the label people see, one line of guidance for the reporter, and the targets in hours.
SCHEMES: dict[str, dict] = {
    'A': {
        'name': 'Severity ladder',
        'levels': [
            {'label': 'P1 · Critical', 'hint': 'The Toolbox or a tool is down, or data is being lost or corrupted.', 'respond': 1, 'resolve': 8},
            {'label': 'P2 · High', 'hint': 'A tool is failing for several people and there is no workaround.', 'respond': 4, 'resolve': 24},
            {'label': 'P3 · Medium', 'hint': 'Something is wrong, but there is a workaround.', 'respond': 8, 'resolve': 72},
            {'label': 'P4 · Low', 'hint': 'Cosmetic issue, question or idea.', 'respond': 24, 'resolve': 168},
        ],
    },
    'B': {
        'name': 'Impact on my work',
        'levels': [
            {'label': 'Urgent', 'hint': 'I am blocked and a field deadline depends on it.', 'respond': 1, 'resolve': 8},
            {'label': 'High', 'hint': 'Results look wrong, or a tool keeps failing for me.', 'respond': 4, 'resolve': 24},
            {'label': 'Normal', 'hint': 'Something is off, but I can work around it.', 'respond': 8, 'resolve': 72},
            {'label': 'Low', 'hint': 'A question, a tidy-up or an idea.', 'respond': 24, 'resolve': 168},
        ],
    },
    'C': {
        'name': 'When you need it',
        'levels': [
            {'label': 'Needed today', 'hint': 'A campaign day or a submission deadline is today.', 'respond': 1, 'resolve': 8},
            {'label': 'This week', 'hint': 'I need it before the end of the week.', 'respond': 4, 'resolve': 96},
            {'label': 'This month', 'hint': 'Needed, but not urgently.', 'respond': 8, 'resolve': 240},
            {'label': 'No rush', 'hint': 'Whenever the team gets to it.', 'respond': 24, 'resolve': 480},
        ],
    },
}
DEFAULT_SCHEME = 'B'

TYPES = [
    'Something is broken',
    'Results look wrong',
    'Data or access request',
    'Idea or improvement',
    'Question',
]

STATUSES = {
    'new': 'New',
    'triaged': 'Triaged',
    'progress': 'In progress',
    'waiting': 'Waiting on reporter',
    'resolved': 'Resolved',
}
OPEN_STATUSES = ('new', 'triaged', 'progress', 'waiting')

LIMITS = {'title': 120, 'description': 4000, 'tool': 120, 'page': 120, 'comment': 2000, 'client': 160, 'job_id': 80}
MAX_PER_HOUR = 5


def scheme_key() -> str:
    key = (os.environ.get('TICKET_PRIORITY_SCHEME') or DEFAULT_SCHEME).strip().upper()
    return key if key in SCHEMES else DEFAULT_SCHEME


def levels() -> list[dict]:
    return SCHEMES[scheme_key()]['levels']


def max_per_hour() -> int:
    try:
        return max(1, int(os.environ.get('TICKET_MAX_PER_HOUR', MAX_PER_HOUR)))
    except ValueError:
        return MAX_PER_HOUR


def teams() -> list[str]:
    """Owners that are not a person: a team others can be assigned to. Set TICKET_OWNERS to a comma-separated list."""
    raw = os.environ.get('TICKET_OWNERS')
    if raw is None:
        raw = 'Data team,Platform on-call'
    return [item.strip() for item in raw.split(',') if item.strip()]


def public_config() -> dict:
    """What the frontend needs to draw the form and the labels."""
    return {
        'scheme': scheme_key(),
        'scheme_name': SCHEMES[scheme_key()]['name'],
        'levels': levels(),
        'types': TYPES,
        'statuses': [{'key': key, 'label': label} for key, label in STATUSES.items()],
        'max_per_hour': max_per_hour(),
    }
