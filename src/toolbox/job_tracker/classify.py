import asyncio
import errno
import hashlib
import os
import traceback
from typing import Mapping, Optional

from toolbox.errors import DataContractError

# What this is: the single place that decides which failure CATEGORY a
# failed job belongs to, so the Reliability page can separate "the platform
# broke" from "the user's file was wrong". The rules are the ones in the
# "Failure capture and categories" section of the Reliability backend spec.
#
#   code_error     any other unhandled exception, or HTTP 500
#   resource       timeouts, out of memory, disk full, HTTP 504
#   dependency     database / network dependency unreachable, HTTP 502/503
#   interrupted    the job was still running when the backend restarted
#                  (a deploy, a Docker rebuild or a crash - not the tool's fault)
#   data_contract  the tool rejected the user's data (DataContractError)
#   user_input     a 4xx the caller caused (bad request, wrong type, too big)
#
# The first three COUNT against the success-rate target. The last three are
# reported but excluded: a restart that kills a running job, a bad upload and
# a rejected dataset say nothing about whether the tool works, so they also
# open no incident and raise no repeated-failure alert.
# SLO_EXCLUDED_CATEGORIES (comma-separated) changes which ones are excluded
# without a code change; set it to 'user_input,data_contract' to count restarts again.

CATEGORIES = ('code_error', 'resource', 'dependency', 'interrupted', 'data_contract', 'user_input')
DEFAULT_EXCLUDED = ('user_input', 'data_contract', 'interrupted')
CATEGORY_HEADER = 'x-error-category'


def excluded_categories() -> tuple[str, ...]:
    raw = os.environ.get('SLO_EXCLUDED_CATEGORIES')
    if raw is None:
        return DEFAULT_EXCLUDED
    return tuple(item.strip() for item in raw.split(',') if item.strip())


def is_counted(category: Optional[str]) -> bool:
    # A failed row with no category (should not happen after the backfill in
    # store.py) is treated as a code error rather than silently dropped from
    # the numbers.
    return (category or 'code_error') not in excluded_categories()


def _class_names(exc: BaseException) -> set[tuple[str, str]]:
    return {(cls.__module__ or '', cls.__name__) for cls in type(exc).__mro__}


def _is_dependency_error(exc: BaseException) -> bool:
    if isinstance(exc, ConnectionError):
        return True
    for module, name in _class_names(exc):
        if module.startswith(('sqlalchemy', 'psycopg2')) and name in ('OperationalError', 'InterfaceError'):
            return True
        if module.startswith(('requests', 'httpx', 'urllib3')) and 'Connect' in name:
            return True
    return False


def _is_resource_error(exc: BaseException) -> bool:
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError, MemoryError)):
        return True
    return isinstance(exc, OSError) and exc.errno == errno.ENOSPC


def classify(
    exc: Optional[BaseException],
    status_code: Optional[int],
    headers: Optional[Mapping[str, str]] = None,
) -> tuple[str, str]:
    """Return (category, error_type) for one failed job.

    `exc` is the exception that escaped the app (None when the app answered
    with an error response instead), `status_code` the HTTP status if one was
    sent, `headers` the response headers lower-cased (only X-Error-Category
    is read).
    """
    if exc is not None:
        error_type = type(exc).__name__
        if isinstance(exc, DataContractError):
            return 'data_contract', error_type
        if _is_resource_error(exc):
            return 'resource', error_type
        if _is_dependency_error(exc):
            return 'dependency', error_type
        return 'code_error', error_type

    error_type = f'HTTP {status_code}' if status_code is not None else 'Unknown'
    declared = (headers or {}).get(CATEGORY_HEADER)
    if declared in CATEGORIES:
        return declared, error_type
    if status_code is not None:
        if 400 <= status_code <= 499:
            return 'user_input', error_type
        if status_code == 504:
            return 'resource', error_type
        if status_code in (502, 503):
            return 'dependency', error_type
    return 'code_error', error_type


def _frames(exc: BaseException) -> list[traceback.FrameSummary]:
    return traceback.extract_tb(exc.__traceback__)[-3:]


def traceback_hash(exc: BaseException) -> Optional[str]:
    """Stable fingerprint of WHERE a crash happened: sha1 of the exception
    type and the innermost three frames (file name, function, line). Two
    runs that die in the same place share a hash, so the Reliability page can
    count them as one cause. File names are reduced to their base name so the
    same crash hashes the same on a laptop and inside the container.
    """
    frames = _frames(exc)
    if not frames:
        return None
    parts = [type(exc).__name__] + [
        f'{os.path.basename(frame.filename)}:{frame.name}:{frame.lineno}' for frame in frames
    ]
    return hashlib.sha1('|'.join(parts).encode('utf-8')).hexdigest()


# How many of the toolbox's own (outer) frames the detail keeps besides the innermost three.
APP_FRAMES = 6


def _is_app_frame(frame: traceback.FrameSummary) -> bool:
    path = frame.filename.replace('\\', '/')
    return '/toolbox/' in path and '/site-packages/' not in path


def describe_exception(exc: BaseException, limit: int = 2000) -> str:
    """Human-readable detail for the Recent failures table: the exception, the innermost three frames and, so the
    caller can be found when the crash is inside a library (a pandas or fuzzy-matching error, say), up to
    APP_FRAMES of the toolbox's own frames above them. Frames are listed outermost first; a long message is cut
    before the frames are, so the place of the crash is never the part that is lost. The hash above stays on the
    innermost three frames, so it does not change."""
    stack = traceback.extract_tb(exc.__traceback__)
    innermost = stack[-3:]
    outer = [frame for frame in stack[:-3] if _is_app_frame(frame)][-APP_FRAMES:]
    frames = [f'  at {os.path.basename(frame.filename)}:{frame.lineno} in {frame.name}' for frame in outer + innermost]
    head = f'{type(exc).__name__}: {exc}'
    body = '\n'.join(frames)
    room = max(limit - len(body) - 1, limit // 4)
    return ('\n'.join([head[:room]] + frames) if frames else head)[:limit]
