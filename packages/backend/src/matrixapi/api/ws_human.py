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


def origin_allowed(websocket: WebSocket) -> bool:
    """Защита от cross-site WebSocket hijacking при cookie-аутентификации."""
    origin = websocket.headers.get("origin")
    if not origin:
        return True
    settings = get_settings()
    allowed = {urlsplit(settings.base_url).netloc.lower()}
    host = websocket.headers.get("host")
    if host:
        allowed.add(host.lower())
    return urlsplit(origin).netloc.lower() in allowed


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
