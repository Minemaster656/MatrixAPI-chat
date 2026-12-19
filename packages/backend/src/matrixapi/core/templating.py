from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.templating import Jinja2Templates

from matrixapi.core.security import get_csrf_token
from matrixapi.services.world import icon_src, is_image_icon

PACKAGE_DIR = Path(__file__).resolve().parent.parent


def _context_processor(request: Request) -> dict[str, Any]:
    """Общие для всех шаблонов переменные: текущий аккаунт и CSRF-токен."""
    return {
        "current_account": getattr(request.state, "account", None),
        "csrf_token": get_csrf_token(request),
    }


templates = Jinja2Templates(
    directory=PACKAGE_DIR / "templates",
    context_processors=[_context_processor],
)
templates.env.globals["is_image_icon"] = is_image_icon
templates.env.globals["icon_src"] = icon_src


def render(
    request: Request,
    name: str,
    context: dict[str, Any] | None = None,
    *,
    status_code: int = 200,
):
    return templates.TemplateResponse(request, name, context, status_code=status_code)
