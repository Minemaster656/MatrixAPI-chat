"""WebSocket для людей: аутентификация по cookie-сессии, чат по локации."""

import logging
from urllib.parse import urlsplit

from fastapi import APIRouter, WebSocket

from matrixapi.core.config import get_settings
from matrixapi.db.models import Account
from matrixapi.realtime.protocol import serve_connection

logger = logging.getLogger(__name__)

router = APIRouter()

CLOSE_UNAUTHORIZED = 4401
CLOSE_FORBIDDEN = 4403


def _hostname(value: str) -> str | None:
    """Возвращает имя хоста из URL или из значения заголовка Host."""
    try:
        parts = urlsplit(value if "://" in value else f"//{value}")
        return parts.hostname
    except ValueError:
        return None


def origin_allowed(websocket: WebSocket) -> bool:
    """Защита от cross-site WebSocket hijacking при cookie-аутентификации.

    Сравниваем только имена хостов, а не netloc: cookie привязаны к хосту и
    игнорируют порт, так что другой порт того же хоста не даёт атакующему
    доступа к сессии. Заодно это чинит подключение за прокси, который
    переписывает ``Host`` без нестандартного порта (например, nginx с ``$host``),
    из-за чего netloc ``origin`` и ``Host`` не совпадали.
    """
    origin = websocket.headers.get("origin")
    if not origin:
        return True
    settings = get_settings()
    allowed = {_hostname(settings.base_url)}
    host = websocket.headers.get("host")
    if host:
        allowed.add(_hostname(host))
    allowed.discard(None)
    origin_host = _hostname(origin)
    if origin_host is None or origin_host not in allowed:
        logger.warning(
            "Отклонено WebSocket-подключение: origin=%r, host=%r, разрешены хосты=%s",
            origin,
            host,
            sorted(allowed),
        )
        return False
    return True


async def _load_account(websocket: WebSocket) -> Account | None:
    account_id = websocket.session.get("account_id")
    if not isinstance(account_id, int):
        return None
    async with websocket.app.state.session_factory() as session:
        return await session.get(Account, account_id)


@router.websocket("/ws")
async def ws_human(websocket: WebSocket) -> None:
    if not origin_allowed(websocket):
        await websocket.close(code=CLOSE_FORBIDDEN)
        return

    account = await _load_account(websocket)
    if account is None:
        await websocket.close(code=CLOSE_UNAUTHORIZED)
        return

    await serve_connection(websocket, account)
