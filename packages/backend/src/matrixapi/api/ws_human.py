"""WebSocket для людей: аутентификация по cookie-сессии, чат по локации."""

import json
import logging
from urllib.parse import urlsplit

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from matrixapi.actions.registry import run_action
from matrixapi.core.config import get_settings
from matrixapi.db.models import Account
from matrixapi.intents.base import Intent, IntentContext, Reply
from matrixapi.intents.slash import SLASH_RESOLVER
from matrixapi.realtime.connection import Connection
from matrixapi.schemas.ws import (
    error_event,
    exit_public,
    hello_event,
    message_public,
    notice_event,
    presence_event,
)
from matrixapi.services.chat import ChatError, create_message, normalize_outgoing
from matrixapi.services.world import exits_for

logger = logging.getLogger(__name__)

router = APIRouter()

CLOSE_UNAUTHORIZED = 4401
CLOSE_FORBIDDEN = 4403
CLOSE_NO_LOCATION = 4400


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

    location = account.current_location
    if location is None:
        await websocket.close(code=CLOSE_NO_LOCATION, reason="Нет локации")
        return

    await websocket.accept()

    app = websocket.app
    hub = app.state.hub
    connection = Connection(
        websocket=websocket, account=account, location_id=location.id
    )

    async with app.state.session_factory() as session:
        exits = [exit_public(edge) for edge in await exits_for(session, location.id)]

    await hub.connect(connection)
    try:
        await hub.send(
            connection,
            hello_event(account, location, hub.occupants(location.id), exits),
        )
        await hub.broadcast(
            location.id,
            presence_event(location.id, hub.occupants(location.id)),
        )
        await _receive_loop(connection)
    except WebSocketDisconnect:
        pass
    finally:
        await hub.disconnect(connection)
        await hub.broadcast(
            location.id,
            presence_event(location.id, hub.occupants(location.id)),
        )


async def _receive_loop(connection: Connection) -> None:
    while True:
        raw = await connection.websocket.receive_text()
        try:
            data = json.loads(raw)
        except TypeError, ValueError:
            await _error(connection, "bad_json", "Ожидался JSON")
            continue
        if not isinstance(data, dict):
            await _error(connection, "bad_event", "Ожидался JSON-объект")
            continue

        event_type = data.get("type")
        if event_type == "ping":
            await connection.websocket.send_json({"type": "pong"})
        elif event_type in ("say", "emote"):
            await _handle_message(
                connection, data, force_kind="emote" if event_type == "emote" else None
            )
        elif event_type == "action":
            action_name = data.get("action")
            if not isinstance(action_name, str) or not action_name:
                await _error(
                    connection, "bad_action", "Поле action должно быть строкой"
                )
                continue
            payload = {
                key: value
                for key, value in data.items()
                if key not in ("type", "action")
            }
            await run_action(connection, action_name, payload)
        else:
            await _error(
                connection, "unknown_event", f"Неизвестный тип события: {event_type!r}"
            )


async def _handle_message(
    connection: Connection, data: dict, *, force_kind: str | None
) -> None:
    app = connection.websocket.app
    settings = app.state.settings
    hub = app.state.hub

    text = data.get("text")
    if not isinstance(text, str):
        await hub.send(
            connection, error_event("bad_message", "Поле text должно быть строкой")
        )
        return

    if force_kind is None and text.strip().startswith("/"):
        await _handle_command(connection, text)
        return

    try:
        kind, clean = normalize_outgoing(text, settings.message_max_length)
    except ChatError as exc:
        await hub.send(connection, error_event(exc.code, str(exc)))
        return
    if force_kind:
        kind = force_kind

    async with app.state.session_factory() as session:
        message = await create_message(
            session,
            location_id=connection.location_id,
            author=connection.account,
            kind=kind,
            text=clean,
        )
    await hub.broadcast(
        connection.location_id,
        {"type": "message", "message": message_public(message)},
    )


async def _handle_command(connection: Connection, text: str) -> None:
    app = connection.websocket.app
    hub = app.state.hub
    async with app.state.session_factory() as session:
        resolution = await SLASH_RESOLVER.resolve(
            text, IntentContext(session=session, account=connection.account)
        )
    if isinstance(resolution, Reply):
        await hub.send(connection, notice_event(resolution.text))
    elif isinstance(resolution, Intent):
        await run_action(connection, resolution.action, resolution.payload)


async def _error(connection: Connection, code: str, message: str) -> None:
    await connection.websocket.app.state.hub.send(
        connection, error_event(code, message)
    )
