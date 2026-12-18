"""WebSocket для ботов: аутентификация по токену в заголовке или ?token=."""

import logging

from fastapi import APIRouter, WebSocket

from matrixapi.db.models import Account
from matrixapi.realtime.protocol import serve_connection
from matrixapi.services.bots import authenticate_token

logger = logging.getLogger(__name__)

router = APIRouter()

CLOSE_UNAUTHORIZED = 4401


def _extract_token(websocket: WebSocket) -> str | None:
    header = websocket.headers.get("authorization")
    if header:
        scheme, _, value = header.partition(" ")
        if scheme.lower() == "bearer" and value.strip():
            return value.strip()
    # Fallback для отладки из браузера; основной способ — Authorization.
    token = websocket.query_params.get("token")
    return token.strip() if token else None


@router.websocket("/ws/bot")
async def ws_bot(websocket: WebSocket) -> None:
    token = _extract_token(websocket)
    account: Account | None = None
    if token:
        async with websocket.app.state.session_factory() as session:
            account = await authenticate_token(session, token)

    if account is None:
        # Принимаем и сразу закрываем: так клиент видит код 4401, а не 403.
        await websocket.accept()
        await websocket.close(code=CLOSE_UNAUTHORIZED, reason="Невалидный токен")
        return

    await serve_connection(websocket, account)
