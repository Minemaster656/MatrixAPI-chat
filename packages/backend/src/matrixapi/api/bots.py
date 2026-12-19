"""Страница управления ботами: создание, редактирование, токен, удаление."""

from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import RedirectResponse

from matrixapi.core.deps import CurrentAccount, SessionDep, SettingsDep
from matrixapi.core.security import verify_csrf
from matrixapi.core.templating import render
from matrixapi.db.models import Account
from matrixapi.services.auth import (
    AccountError,
    validate_accent_color,
    validate_bio,
    validate_display_name,
)
from matrixapi.services.avatars import AvatarError, delete_avatar, save_avatar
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


def _avatar_output_size(request: Request) -> int:
    app_settings = getattr(request.app.state, "settings", None)
    return app_settings.avatar_size if app_settings is not None else 512


async def _render_bots(
    request: Request,
    session,
    account: Account,
    *,
    error: str | None = None,
    saved: str | None = None,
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
            "saved": saved,
            "new_token": new_token,
            "token_bot": token_bot,
            "avatar_output_size": _avatar_output_size(request),
        },
        status_code=status_code,
    )


async def _render_bot_edit(
    request: Request,
    bot: Account,
    *,
    error: str | None = None,
    status_code: int = status.HTTP_200_OK,
):
    return render(
        request,
        "bot_edit.html",
        {
            "bot": bot,
            "error": error,
            "avatar_output_size": _avatar_output_size(request),
        },
        status_code=status_code,
    )


@router.get("/bots")
async def bots_page(
    request: Request,
    session: SessionDep,
    account: CurrentAccount,
    saved: str | None = None,
):
    return await _render_bots(request, session, account, saved=saved)


@router.post("/bots")
async def bots_create(
    request: Request,
    session: SessionDep,
    account: CurrentAccount,
    settings: SettingsDep,
    handle: Annotated[str, Form()] = "",
    display_name: Annotated[str, Form()] = "",
    accent_color: Annotated[str, Form()] = "#533483",
    avatar: Annotated[UploadFile | None, File()] = None,
    csrf_token: Annotated[str, Form()] = "",
):
    verify_csrf(request, csrf_token)
    new_avatar: str | None = None
    try:
        if avatar is not None and avatar.filename:
            new_avatar = await save_avatar(settings, avatar)
        bot, token = await create_bot(
            session,
            account,
            handle=handle,
            display_name=display_name,
            accent_color=accent_color,
            world=request.app.state.world,
            spawn_location=settings.spawn_location,
            avatar_path=new_avatar,
        )
    except (AccountError, AvatarError) as exc:
        if new_avatar:
            await delete_avatar(settings, new_avatar)
        return await _render_bots(
            request,
            session,
            account,
            error=str(exc),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return await _render_bots(request, session, account, new_token=token, token_bot=bot)


@router.get("/bots/{bot_id}/edit")
async def bot_edit_page(
    request: Request,
    bot_id: int,
    session: SessionDep,
    account: CurrentAccount,
):
    bot = await get_bot_for_developer(session, bot_id, account.id)
    if bot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Бот не найден"
        )
    return await _render_bot_edit(request, bot)


@router.post("/bots/{bot_id}/edit")
async def bot_edit_submit(
    request: Request,
    bot_id: int,
    session: SessionDep,
    account: CurrentAccount,
    settings: SettingsDep,
    display_name: Annotated[str, Form()] = "",
    bio: Annotated[str, Form()] = "",
    accent_color: Annotated[str, Form()] = "#533483",
    avatar: Annotated[UploadFile | None, File()] = None,
    csrf_token: Annotated[str, Form()] = "",
):
    verify_csrf(request, csrf_token)
    bot = await get_bot_for_developer(session, bot_id, account.id)
    if bot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Бот не найден"
        )

    new_avatar: str | None = None
    try:
        display_name = validate_display_name(display_name)
        bio = validate_bio(bio)
        accent_color = validate_accent_color(accent_color)
        if avatar is not None and avatar.filename:
            new_avatar = await save_avatar(settings, avatar)
    except (AccountError, AvatarError) as exc:
        return await _render_bot_edit(
            request, bot, error=str(exc), status_code=status.HTTP_400_BAD_REQUEST
        )

    old_avatar = bot.avatar_path
    bot.display_name = display_name
    bot.bio = bio
    bot.accent_color = accent_color
    if new_avatar:
        bot.avatar_path = new_avatar
    try:
        await session.commit()
    except Exception:
        if new_avatar:
            await delete_avatar(settings, new_avatar)
        raise
    if new_avatar and old_avatar and old_avatar != new_avatar:
        await delete_avatar(settings, old_avatar)

    return RedirectResponse("/bots?saved=bot", status_code=status.HTTP_303_SEE_OTHER)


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
