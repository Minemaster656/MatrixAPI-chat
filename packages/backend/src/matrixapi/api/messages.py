from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from matrixapi.core.deps import OptionalAccount, SessionDep
from matrixapi.schemas.ws import message_public
from matrixapi.services.chat import recent_messages
from matrixapi.services.world import get_location_by_slug

router = APIRouter(prefix="/api")


@router.get("/locations/{slug}/messages")
async def location_messages(
    slug: str,
    session: SessionDep,
    account: OptionalAccount,
    before: int | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Требуется вход"
        )
    location = await get_location_by_slug(session, slug)
    if location is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Локация не найдена"
        )
    messages, has_more = await recent_messages(
        session, location_id=location.id, limit=limit, before=before
    )
    return {
        "messages": [message_public(message) for message in messages],
        "has_more": has_more,
    }
