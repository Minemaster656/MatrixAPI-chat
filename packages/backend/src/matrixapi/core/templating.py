from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.templating import Jinja2Templates
from jinja2 import pass_context

from matrixapi.core.security import get_csrf_token
from matrixapi.services.world import icon_src, is_image_icon

PACKAGE_DIR = Path(__file__).resolve().parent.parent


def _context_processor(request: Request) -> dict[str, Any]:
    """Общие для всех шаблонов переменные: текущий аккаунт и CSRF-токен."""
    return {
        "current_account": getattr(request.state, "account", None),
        "csrf_token": get_csrf_token(request),
    }


def _request_scheme(request: Request) -> str:
    """Схема запроса с учётом ``X-Forwarded-Proto`` от реверс-прокси."""
    forwarded = request.headers.get("x-forwarded-proto", "")
    proto = forwarded.split(",")[0].strip().lower()
    if proto in ("http", "https"):
        return proto
    return request.url.scheme


def _websocket_scheme(request: Request) -> str:
    """``ws`` для HTTP-запроса, ``wss`` для HTTPS."""
    return "wss" if _request_scheme(request) == "https" else "ws"


@pass_context
def _static_url(context: Any, path: str) -> str:
    """Относительный URL статики: не зависит от схемы/хоста за реверс-прокси.

    ``url_for('static', ...)`` строит абсолютный URL из запроса и за HTTPS-
    прокси без forwarded-заголовков даёт ``http://localhost/...`` — браузер
    блокирует такие файлы как mixed content. Здесь всегда только путь.
    """
    request = context["request"]
    return str(request.app.url_path_for("static", path=path))


templates = Jinja2Templates(
    directory=PACKAGE_DIR / "templates",
    context_processors=[_context_processor],
)
templates.env.globals["is_image_icon"] = is_image_icon
templates.env.globals["icon_src"] = icon_src
templates.env.globals["static_url"] = _static_url
templates.env.globals["request_scheme"] = _request_scheme
templates.env.globals["websocket_scheme"] = _websocket_scheme


def render(
    request: Request,
    name: str,
    context: dict[str, Any] | None = None,
    *,
    status_code: int = 200,
):
    return templates.TemplateResponse(request, name, context, status_code=status_code)
