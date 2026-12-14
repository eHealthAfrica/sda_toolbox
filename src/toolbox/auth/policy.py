"""Who may call what.

One ordered table; the first rule that matches the request's method and path decides. A path no rule names is a
tool route, open to every signed-in role, because the tools are what every role is for. Everything that is not a
tool is listed here by name.

Roles
  admin    everything, including user management
  manager  the tools, plus the Reliability page (job statistics, incidents, the PDF report)
  analyst  the tools only
"""
import re
from typing import Optional

PUBLIC = None  # no sign-in needed

ADMIN = frozenset({'admin'})
STAFF = frozenset({'admin', 'manager'})
EVERYONE = frozenset({'admin', 'manager', 'analyst'})

# (method or None for any, path pattern, roles or PUBLIC). Order matters.
RULES: list[tuple[Optional[str], str, Optional[frozenset]]] = [
    # Open: the API's own docs, and the probes that must work when nobody is signed in (a container healthcheck,
    # an uptime service pointed at /ready).
    (None, r'^/(docs|redoc|openapi\.json|health|ready)$', PUBLIC),
    (None, r'^/docs/oauth2-redirect$', PUBLIC),
    ('POST', r'^/auth/login$', PUBLIC),
    # Any signed-in person.
    (None, r'^/auth/(me|logout|password)$', EVERYONE),
    # Administrators only.
    (None, r'^/auth(/.*)?$', ADMIN),
    ('GET', r'^/jobs/summary$', ADMIN),
    ('GET', r'^/alerts$', ADMIN),
    ('GET', r'^/dataops/thresholds$', ADMIN),
    (None, r'^/uuid_cache/?$', ADMIN),
    # The Reliability page: job statistics, the failed-job list, incidents (read and acknowledge/resolve), the PDF.
    ('GET', r'^/jobs/stats$', STAFF),
    ('GET', r'^/jobs/report$', STAFF),
    ('GET', r'^/jobs/?$', STAFF),
    (None, r'^/incidents(/.*)?$', STAFF),
    # Tickets. Anyone signed in raises and follows their own (ownership is checked in tickets/service.py); the queue,
    # the numbers and every change to a ticket are for administrators.
    ('GET', r'^/tickets/?$', ADMIN),
    ('GET', r'^/tickets/(stats|owners)$', ADMIN),
    ('PATCH', r'^/tickets/\d+$', ADMIN),
    ('POST', r'^/tickets/\d+/asana$', ADMIN),
    (None, r'^/tickets(/.*)?$', EVERYONE),
    # The live log on every tool page, and the upload-size lookup the upload forms make.
    ('GET', r'^/jobs/[^/]+/logs$', EVERYONE),
    ('GET', r'^/upload-limit$', EVERYONE),
]

_COMPILED = [(method, re.compile(pattern), roles) for method, pattern, roles in RULES]


def roles_allowed(method: str, path: str) -> Optional[frozenset]:
    """The roles that may make this request, or None when it needs no sign-in."""
    for rule_method, pattern, roles in _COMPILED:
        if (rule_method is None or rule_method == method) and pattern.match(path):
            return roles
    return EVERYONE


def is_public(method: str, path: str) -> bool:
    return roles_allowed(method, path) is PUBLIC
