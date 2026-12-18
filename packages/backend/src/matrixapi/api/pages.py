from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select

from matrixapi.core.deps import CurrentAccount, OptionalAccount, SessionDep
from matrixapi.core.templating import render
from matrixapi.db.models import Account, Location
from matrixapi.services.auth import normalize_handle

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
async def index(request: Request, session: SessionDep, account: OptionalAccount):
    location_count = await session.scalar(select(func.count()).select_from(Location))
    return render(request, "index.html", {"location_count": location_count or 0})


@router.get("/profile/{handle}", response_class=HTMLResponse)
async def profile_page(
    request: Request,
    session: SessionDep,
    viewer: OptionalAccount,
    handle: str,
):
    profile = await session.scalar(
        select(Account).where(Account.handle == normalize_handle(handle))
    )
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Профиль не найден"
        )
    return render(
        request,
        "profile.html",
        {
            "profile": profile,
            "is_self": viewer is not None and viewer.id == profile.id,
        },
    )


@router.get("/play", response_class=HTMLResponse)
async def play_page(request: Request, account: CurrentAccount):
    return render(request, "play.html", {"location": account.current_location})
