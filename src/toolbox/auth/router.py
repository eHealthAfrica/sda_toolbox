"""The /auth routes: sign in and out, who am I, change my password, and (administrators) manage users.

Who may call which route is decided in policy.py, before a request gets here.
"""
from typing import Optional

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field

from toolbox.auth import service
from toolbox.auth.middleware import bearer_token

router = APIRouter(prefix='/auth', tags=['Auth'])


def _user(request: Request) -> dict:
    return request.scope['user']


def _token(request: Request) -> str:
    return request.scope.get('auth_token') or bearer_token(dict(request.scope.get('headers') or []))


class LoginBody(BaseModel):
    username: str = Field(max_length=254)
    password: str = Field(max_length=1000)


class PasswordBody(BaseModel):
    current_password: str = Field(max_length=1000)
    new_password: str = Field(max_length=1000)


class NewUserBody(BaseModel):
    username: str = Field(max_length=254)
    name: str = Field(max_length=200)
    role: str
    # Leave out to have a temporary password generated (shown once, in the answer).
    password: Optional[str] = Field(default=None, max_length=1000)


class UserPatchBody(BaseModel):
    username: Optional[str] = Field(default=None, max_length=254)
    name: Optional[str] = Field(default=None, max_length=200)
    role: Optional[str] = None
    is_active: Optional[bool] = None


class ResetBody(BaseModel):
    password: Optional[str] = Field(default=None, max_length=1000)


@router.post('/login')
def login(body: LoginBody, request: Request) -> dict:
    """Start a session. Returns a token to send as `Authorization: Bearer <token>` on every later request."""
    client = request.scope.get('client')
    token, expires_at, user = service.authenticate(
        body.username, body.password, ip=client[0] if client else None, user_agent=request.headers.get('user-agent'),
    )
    return {'token': token, 'expires_at': expires_at, 'user': user}


@router.post('/logout', status_code=204)
def logout(request: Request) -> Response:
    service.end_session(_token(request))
    return Response(status_code=204)


@router.get('/me')
def me(request: Request) -> dict:
    return {'user': _user(request)}


@router.post('/password')
def change_password(body: PasswordBody, request: Request) -> dict:
    """Change your own password. Your other sessions are signed out; this one stays."""
    user = service.change_own_password(_user(request), body.current_password, body.new_password, keep_token=_token(request))
    return {'user': user}


@router.get('/users')
def users_list() -> dict:
    return {'users': service.list_users()}


@router.post('/users', status_code=201)
def users_create(body: NewUserBody, request: Request) -> dict:
    """Add a user. With no `password`, a temporary one is generated and returned once as `temporary_password`.
    Either way the person must change it at their first sign-in."""
    user, temporary = service.create_user(body.username, body.name, body.role, body.password,
                                          must_change_password=True, actor=_user(request)['username'])
    return {'user': user, 'temporary_password': temporary}


@router.patch('/users/{user_id}')
def users_patch(user_id: str, body: UserPatchBody, request: Request) -> dict:
    """Change a person's user name, name or role, or switch the account off or on. A role change or switch-off ends their sessions."""
    return {'user': service.update_user(user_id, _user(request), **body.model_dump(exclude_unset=True))}


@router.post('/users/{user_id}/reset-password')
def users_reset_password(user_id: str, body: ResetBody, request: Request) -> dict:
    """Give someone a new password (generated when `password` is left out). It is shown once; they must change
    it at their next sign-in, and they are signed out everywhere now."""
    user, temporary = service.admin_reset_password(user_id, _user(request), body.password)
    return {'user': user, 'temporary_password': temporary}


@router.get('/events')
def events(limit: int = Query(100, ge=1, le=500)) -> dict:
    """The newest sign-in and user-management events (never passwords)."""
    return {'events': service.recent_events(limit)}
