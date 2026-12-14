"""The /tickets routes.

Which roles may call each route is decided in auth/policy.py before a request gets here. What a person may do to
one particular ticket (their own, or any as an administrator) is decided in service.py.
"""
from typing import Optional

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from toolbox.tickets import asana, config, notify, service

router = APIRouter(prefix='/tickets', tags=['Tickets'])


def _user(request: Request) -> dict:
    return request.scope['user']


class NewTicketBody(BaseModel):
    title: str = Field(max_length=300)
    description: str = Field(default='', max_length=8000)
    type: int
    tool: str = Field(default='', max_length=300)
    page: str = Field(default='', max_length=300)
    job_id: Optional[str] = Field(default=None, max_length=120)
    rank: int
    client: str = Field(default='', max_length=400)


class TicketPatchBody(BaseModel):
    status: Optional[str] = None
    owner: Optional[str] = Field(default=None, max_length=200)
    rank: Optional[int] = None


class CommentBody(BaseModel):
    body: str = Field(max_length=6000)
    internal: bool = False


@router.get('/config')
def get_config() -> dict:
    """The priority levels, ticket types and statuses the form and the labels are drawn from, and whether Slack and
    Asana are set up (so the screens can say whether the team is told straight away, and offer "Send to Asana")."""
    return {**config.public_config(), 'slack': notify.configured(), 'asana': asana.configured()}


@router.post('')
def create(body: NewTicketBody, request: Request) -> dict:
    """Raise a ticket as the signed-in person."""
    return service.create_ticket(
        _user(request), title=body.title, description=body.description, type_=body.type, tool=body.tool,
        page=body.page, job_id=body.job_id, rank=body.rank, client=body.client,
    )


@router.get('/mine')
def mine(request: Request) -> dict:
    """The signed-in person's own tickets, with how many have a reply they have not read."""
    return service.my_tickets(_user(request))


@router.get('')
def queue(
    status: str = Query('open', description="'open', 'all', or one status"),
    rank: Optional[int] = Query(None, ge=0, le=3),
    tool: Optional[str] = Query(None, max_length=200),
    search: Optional[str] = Query(None, max_length=120),
) -> dict:
    """Every ticket (administrators), open first, most urgent first."""
    return {'tickets': service.list_tickets(status=status, rank=rank, tool=tool, search=search), 'tools': service.tool_names()}


@router.get('/stats')
def stats() -> dict:
    return service.stats()


@router.get('/owners')
def owners() -> dict:
    return {'owners': service.owners()}


@router.get('/{number}')
def detail(number: int, request: Request) -> dict:
    return service.get_ticket(_user(request), number)


@router.patch('/{number}')
def update(number: int, body: TicketPatchBody, request: Request) -> dict:
    """Triage (administrators): status, owner, priority."""
    return service.update_ticket(number, _user(request), status=body.status, owner=body.owner, rank=body.rank)


@router.post('/{number}/asana')
def send_to_asana(number: int, request: Request) -> dict:
    """Make the Asana subtask for a ticket that has none (administrators). A ticket that has one is left alone."""
    return service.send_to_asana(_user(request), number)


@router.post('/{number}/comments')
def comment(number: int, body: CommentBody, request: Request) -> dict:
    return service.add_comment(_user(request), number, body.body, internal=body.internal)


@router.post('/{number}/seen')
def seen(number: int, request: Request) -> dict:
    service.mark_seen(_user(request), number)
    return {'ok': True}
