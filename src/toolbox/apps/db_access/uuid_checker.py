from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query
from starlette.concurrency import run_in_threadpool

from toolbox.tools import uuid_cache, clear_uuid_cache, search_uuid_cache, search_uuid_cache_many
from toolbox.tools.helper import uuid_cache_stats
from toolbox.configs import CONFIG
from toolbox.access import ReadDBData
from toolbox.models.db import Availability, GeneratedUUIDs, UUIDResponse, UUIDResponses, Reasons

router = APIRouter()


@router.get("/uuid_check", tags=['Accessor'],  response_model=UUIDResponse)
@uuid_cache
async def uuid_exist(uuid: UUID, reserve: Annotated[bool, Query()] = True) -> UUIDResponse:
    settlements_table = CONFIG['DATASETS']['settlements']
    # Database calls block, so they run in a worker thread; this is not a heavy job, so it does not queue behind them.
    found = await run_in_threadpool(
        lambda: bool(ReadDBData(settlements_table, False).existing_values('eha_guid', [str(uuid)])))
    if found:
        return UUIDResponse(uuid=uuid, is_available=Availability.NOT_AVAILABLE, reason=Reasons.IN_MLOS)

    # Not in the MLoS: it may still be spoken for by an earlier check (reserved, not yet in the MLoS).
    if await run_in_threadpool(search_uuid_cache, str(uuid)):
        return UUIDResponse(uuid=uuid, is_available=Availability.NOT_AVAILABLE, reason=Reasons.RESERVED)

    # Available. `uuid_cache` reserves it on the way out unless `reserve=False`.
    return UUIDResponse(uuid=uuid, is_available=Availability.AVAILABLE)


@router.get("/uuid_cache", tags=['Accessor'])
async def read_uuid_cache() -> dict:
    """How many UUIDs are reserved, and when the oldest and newest were reserved. Read-only; the Admin page
    shows it before offering to clear the reservations."""
    return await run_in_threadpool(uuid_cache_stats)


@router.delete("/uuid_cache", tags=['Accessor'])
async def wipe_uuid_cache() -> dict[str, int]:
    """Remove every reserved UUID. Run it after a new MLoS version is loaded, when the reserved
    UUIDs have been adopted into it. Not used by the frontend."""
    cleared = await run_in_threadpool(clear_uuid_cache)
    return {'cleared': cleared}


@router.post("/uuid_batch_checker", tags=['Accessor'], response_model=UUIDResponses)
@uuid_cache
async def batch_check_uuid_exist(uuids: list[UUID]) -> UUIDResponses:

    settlements_table = CONFIG['DATASETS']['settlements']

    def check_all() -> list[UUIDResponse]:
        reader = ReadDBData(settlements_table, False)
        distinct = list(dict.fromkeys(str(uuid) for uuid in uuids))
        in_mlos = reader.existing_values('eha_guid', distinct)
        # One lookup for everything not in the MLoS, rather than one per UUID.
        reserved = search_uuid_cache_many(guid for guid in distinct if guid not in in_mlos)

        results = []
        seen_available: set[str] = set()
        for uuid in uuids:
            guid = str(uuid)
            if guid in in_mlos:
                results.append(UUIDResponse(uuid=uuid, is_available=Availability.NOT_AVAILABLE, reason=Reasons.IN_MLOS))
            elif guid in reserved or guid in seen_available:
                results.append(UUIDResponse(uuid=uuid, is_available=Availability.NOT_AVAILABLE, reason=Reasons.RESERVED))
            else:
                seen_available.add(guid)
                results.append(UUIDResponse(uuid=uuid, is_available=Availability.AVAILABLE))
        return results

    # Available ones are reserved by `uuid_cache` on the way out.
    return UUIDResponses(response=await run_in_threadpool(check_all))


MAX_GENERATE = 10_000
_MAX_GENERATE_ROUNDS = 10


@router.get("/uuid_generate", tags=['Accessor'], response_model=GeneratedUUIDs)
async def generate_uuids(number: int = Query(..., ge=1, le=MAX_GENERATE,
                                             description='How many new UUIDs to generate')) -> GeneratedUUIDs:
    """Generate `number` new UUIDs that are neither in the MLoS nor reserved.

    Each candidate goes through `batch_check_uuid_exist`, which also reserves the available ones, so they are
    not handed out again. Any candidate that is taken is replaced with a fresh one and checked again."""
    accepted: list[UUID] = []
    regenerated = 0
    for _ in range(_MAX_GENERATE_ROUNDS):
        wanted = number - len(accepted)
        if wanted == 0:
            break
        checked = await batch_check_uuid_exist([uuid4() for _ in range(wanted)])
        available = [r.uuid for r in checked.response if r.is_available == Availability.AVAILABLE]
        regenerated += wanted - len(available)
        accepted.extend(available)

    if len(accepted) < number:
        # A uuid4 collision is astronomically unlikely; repeated misses mean something is wrong, not bad luck.
        raise HTTPException(status_code=503, detail=f'Could only generate {len(accepted)} of {number} available '
                                                    f'UUIDs after {_MAX_GENERATE_ROUNDS} rounds; try again.')
    return GeneratedUUIDs(uuids=accepted, regenerated=regenerated)
