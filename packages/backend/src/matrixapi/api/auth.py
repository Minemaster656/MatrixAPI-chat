from typing import Annotated

from fastapi import APIRouter, Form, Request, status
from fastapi.responses import RedirectResponse

from matrixapi.core.deps import OptionalAccount, SessionDep, SettingsDep
from matrixapi.core.security import rotate_session, verify_csrf
from matrixapi.core.templating import render
from matrixapi.services.auth import AccountError, authenticate, register_human

router = APIRouter()


def safe_next(value: str, default: str = "/play") -> str:
    """Разрешаем только локальные пути — без open redirect."""
    if (
        not value
        or not value.startswith("/")
        or value.startswith("//")
        or "\\" in value
    ):
        return default
    return value


@router.get("/login")
async def login_page(request: Request, account: OptionalAccount, next: str = "/play"):
    return render(
        request, "login.html", {"next": safe_next(next), "error": None, "handle": ""}
    )


@router.post("/login")
async def login_submit(
    request: Request,
    session: SessionDep,
    handle: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    next: Annotated[str, Form()] = "/play",
    csrf_token: Annotated[str, Form()] = "",
):
    verify_csrf(request, csrf_token)
    account = await authenticate(session, handle, password)
    if account is None:
        return render(
            request,
            "login.html",
            {
                "next": safe_next(next),
                "error": "Неверный логин или пароль",
                "handle": handle,
            },
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    rotate_session(request, account.id)
    return RedirectResponse(safe_next(next), status_code=status.HTTP_303_SEE_OTHER)


@router.get("/register")
async def register_page(request: Request, account: OptionalAccount):
    return render(
        request,
        "register.html",
        {"error": None, "handle": "", "display_name": ""},
    )


@router.post("/register")
async def register_submit(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    handle: Annotated[str, Form()] = "",
    display_name: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    password_repeat: Annotated[str, Form()] = "",
    csrf_token: Annotated[str, Form()] = "",
):
    verify_csrf(request, csrf_token)
    try:
        account = await register_human(
            session,
            handle=handle,
            display_name=display_name,
            password=password,
            password_repeat=password_repeat,
            world=request.app.state.world,
            spawn_location=settings.spawn_location,
        )
    except AccountError as exc:
        return render(
            request,
            "register.html",
            {"error": str(exc), "handle": handle, "display_name": display_name},
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    rotate_session(request, account.id)
    return RedirectResponse("/settings", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/logout")
async def logout(
    request: Request,
    csrf_token: Annotated[str, Form()] = "",
):
    verify_csrf(request, csrf_token)
    request.session.clear()
    return RedirectResponse("/", status_code=status.HTTP_303_SEE_OTHER)
