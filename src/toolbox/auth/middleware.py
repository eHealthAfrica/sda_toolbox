"""The gate in front of every route.

A plain ASGI middleware, for the same reason JobLoggingMiddleware is one: it must not buffer or re-stream the
streaming downloads the tools return. It sits between CORS (outside, so a refusal still carries the CORS
headers the browser needs to read it) and JobLoggingMiddleware (inside, so a refused request is not recorded as
a failed tool run and never counts against the success rate).
"""
import hmac
import logging
import os

import anyio
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from toolbox.auth import policy, service

logger = logging.getLogger(__name__)

CANARY_HEADER = b'x-canary'
# Allowed while a password change is pending, so a person who must change it can do exactly that and no more.
_PENDING_CHANGE_ALLOWED = ('/auth/me', '/auth/password', '/auth/logout')


def auth_enabled() -> bool:
    """AUTH_ENABLED=0 switches the gate off (local experiments and old tests only). On by default."""
    return os.environ.get('AUTH_ENABLED', '1').strip().lower() not in {'0', 'false', 'no', 'off'}


def bearer_token(headers: dict) -> str:
    value = headers.get(b'authorization', b'').decode('latin-1').strip()
    if value[:7].lower() == 'bearer ':
        return value[7:].strip()
    return ''


def _is_canary(headers: dict) -> bool:
    """The canary script proves itself with the shared CANARY_TOKEN, as it already does for the job tracker. It
    gets the analyst's access (the tools) and nothing more."""
    expected = os.environ.get('CANARY_TOKEN', '')
    supplied = headers.get(CANARY_HEADER, b'').decode('latin-1')
    return bool(expected and supplied and hmac.compare_digest(expected, supplied))


def _refuse(status_code: int, message: str, code: str | None = None) -> JSONResponse:
    # Same shape the app's ToolBoxExceptions use ({msg, detail, status_code}), which the frontend already reads.
    body = {'msg': message, 'detail': '', 'status_code': status_code}
    if code:
        body['code'] = code
    headers = {'WWW-Authenticate': 'Bearer'} if status_code == 401 else {}
    return JSONResponse(body, status_code=status_code, headers=headers)


class AuthMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http' or not auth_enabled():
            await self.app(scope, receive, send)
            return

        method, path = scope['method'], scope['path']
        if method == 'OPTIONS':  # CORS preflight; CORSMiddleware normally answers it before it gets here
            await self.app(scope, receive, send)
            return

        allowed = policy.roles_allowed(method, path)
        if allowed is policy.PUBLIC:
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get('headers') or [])
        user = None
        token = bearer_token(headers)
        if token:
            user = await anyio.to_thread.run_sync(service.resolve_session, token)

        if user is None:
            if allowed == policy.EVERYONE and _is_canary(headers):
                scope['user'] = {'id': 'canary', 'username': 'canary', 'name': 'Canary', 'role': 'analyst',
                                 'must_change_password': False}
                await self.app(scope, receive, send)
                return
            response = _refuse(401, 'Sign in to continue.', code='not_signed_in' if not token else 'session_expired')
            await response(scope, receive, send)
            return

        if user['must_change_password'] and path not in _PENDING_CHANGE_ALLOWED:
            response = _refuse(403, 'You must choose a new password before you continue.', code='password_change_required')
            await response(scope, receive, send)
            return

        if user['role'] not in allowed:
            logger.info('auth: %s (%s) was refused %s %s', user['username'], user['role'], method, path)
            response = _refuse(403, 'Your role does not include access to this.', code='forbidden')
            await response(scope, receive, send)
            return

        scope['user'] = user
        scope['auth_token'] = token
        await self.app(scope, receive, send)
