"""Страница управления ботами: создание, перевыпуск токена, удаление."""

from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request, status
from fastapi.responses import RedirectResponse

from matrixapi.core.deps import CurrentAccount, SessionDep, SettingsDep
from matrixapi.core.security import verify_csrf
from matrixapi.core.templating import render
from matrixapi.db.models import Account
from matrixapi.services.auth import AccountError
from matrixapi.services.avatars import delete_avatar
from matrixapi.services.bots import (
    create_bot,
    delete_bot,
    get_bot_for_developer,
    list_bots,
    regenerate_token,
)

router = APIRouter()

# Тот же код, что у /ws/bot: библиотека не переподключается после него.
CLOSE_UNAUTHORIZED = 4401


async def _render_bots(
    request: Request,
    session,
    account: Account,
    *,
    error: str | None = None,
    new_token: str | None = None,
    token_bot: Account | None = None,
    status_code: int = status.HTTP_200_OK,
):
    bots = await list_bots(session, account.id)
    return render(
        request,
        "bots.html",
        {
            "bots": bots,
            "locations": request.app.state.world.locations,
            "error": error,
            "new_token": new_token,
            "token_bot": token_bot,
        },
        status_code=status_code,
    )


@router.get("/bots")
async def bots_page(request: Request, session: SessionDep, account: CurrentAccount):
    return await _render_bots(request, session, account)


@router.post("/bots")
async def bots_create(
    request: Request,
    session: SessionDep,
    account: CurrentAccount,
    settings: SettingsDep,
    handle: Annotated[str, Form()] = "",
    display_name: Annotated[str, Form()] = "",
    accent_color: Annotated[str, Form()] = "#533483",
    csrf_token: Annotated[str, Form()] = "",
):
    verify_csrf(request, csrf_token)
    try:
        bot, token = await create_bot(
            session,
            account,
            handle=handle,
            display_name=display_name,
            accent_color=accent_color,
            world=request.app.state.world,
            spawn_location=settings.spawn_location,
        )
    except AccountError as exc:
        return await _render_bots(
            request,
            session,
            account,
            error=str(exc),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return await _render_bots(request, session, account, new_token=token, token_bot=bot)


@router.post("/bots/{bot_id}/token")
async def bots_regenerate_token(
    request: Request,
    bot_id: int,
    session: SessionDep,
    account: CurrentAccount,
    csrf_token: Annotated[str, Form()] = "",
):
    verify_csrf(request, csrf_token)
    bot = await get_bot_for_developer(session, bot_id, account.id)
    if bot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Бот не найден"
        )

    token = await regenerate_token(session, bot)
    await request.app.state.hub.close_account(
        bot.id, code=CLOSE_UNAUTHORIZED, reason="Токен перевыпущен"
    )
    return await _render_bots(request, session, account, new_token=token, token_bot=bot)


@router.post("/bots/{bot_id}/delete")
async def bots_delete(
    request: Request,
    bot_id: int,
    session: SessionDep,
    account: CurrentAccount,
    settings: SettingsDep,
    csrf_token: Annotated[str, Form()] = "",
):
    verify_csrf(request, csrf_token)
    bot = await get_bot_for_developer(session, bot_id, account.id)
    if bot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Бот не найден"
        )

    avatar = bot.avatar_path
    await delete_bot(session, bot)
    await request.app.state.hub.close_account(
        bot_id, code=CLOSE_UNAUTHORIZED, reason="Бот удалён"
    )
    if avatar:
        await delete_avatar(settings, avatar)
    return RedirectResponse("/bots", status_code=status.HTTP_303_SEE_OTHER)
