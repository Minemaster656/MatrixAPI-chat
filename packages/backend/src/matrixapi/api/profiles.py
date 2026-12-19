from typing import Annotated

from fastapi import APIRouter, File, Form, Request, UploadFile, status
from fastapi.responses import RedirectResponse

from matrixapi.core.deps import CurrentAccount, SessionDep, SettingsDep
from matrixapi.core.security import verify_csrf
from matrixapi.core.templating import render
from matrixapi.services.auth import (
    AccountError,
    change_password,
    validate_accent_color,
    validate_bio,
    validate_display_name,
)
from matrixapi.services.avatars import AvatarError, delete_avatar, save_avatar

router = APIRouter()


def _settings_page(
    request: Request,
    account,
    *,
    error: str | None = None,
    saved: str | None = None,
    status_code: int = status.HTTP_200_OK,
):
    app_settings = getattr(request.app.state, "settings", None)
    return render(
        request,
        "settings.html",
        {
            "account": account,
            "error": error,
            "saved": saved,
            "avatar_output_size": (
                app_settings.avatar_size if app_settings is not None else 512
            ),
        },
        status_code=status_code,
    )


@router.get("/settings")
async def settings_page(
    request: Request, account: CurrentAccount, saved: str | None = None
):
    return _settings_page(request, account, saved=saved)


@router.post("/settings/profile")
async def settings_profile_submit(
    request: Request,
    session: SessionDep,
    account: CurrentAccount,
    settings: SettingsDep,
    display_name: Annotated[str, Form()] = "",
    bio: Annotated[str, Form()] = "",
    accent_color: Annotated[str, Form()] = "",
    avatar: Annotated[UploadFile | None, File()] = None,
    csrf_token: Annotated[str, Form()] = "",
):
    verify_csrf(request, csrf_token)

    new_avatar: str | None = None
    try:
        display_name = validate_display_name(display_name)
        bio = validate_bio(bio)
        accent_color = validate_accent_color(accent_color)
        if avatar is not None and avatar.filename:
            new_avatar = await save_avatar(settings, avatar)
    except (AccountError, AvatarError) as exc:
        return _settings_page(
            request, account, error=str(exc), status_code=status.HTTP_400_BAD_REQUEST
        )

    old_avatar = account.avatar_path
    account.display_name = display_name
    account.bio = bio
    account.accent_color = accent_color
    if new_avatar:
        account.avatar_path = new_avatar
    try:
        await session.commit()
    except Exception:
        if new_avatar:
            await delete_avatar(settings, new_avatar)
        raise
    if new_avatar and old_avatar and old_avatar != new_avatar:
        await delete_avatar(settings, old_avatar)

    return RedirectResponse(
        "/settings?saved=profile", status_code=status.HTTP_303_SEE_OTHER
    )


@router.post("/settings/password")
async def settings_password_submit(
    request: Request,
    session: SessionDep,
    account: CurrentAccount,
    current_password: Annotated[str, Form()] = "",
    new_password: Annotated[str, Form()] = "",
    new_password_repeat: Annotated[str, Form()] = "",
    csrf_token: Annotated[str, Form()] = "",
):
    verify_csrf(request, csrf_token)
    try:
        await change_password(
            session,
            account,
            current_password=current_password,
            new_password=new_password,
            new_password_repeat=new_password_repeat,
        )
    except AccountError as exc:
        return _settings_page(
            request, account, error=str(exc), status_code=status.HTTP_400_BAD_REQUEST
        )
    return RedirectResponse(
        "/settings?saved=password", status_code=status.HTTP_303_SEE_OTHER
    )
