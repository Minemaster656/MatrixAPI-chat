"""Общий протокол WebSocket-соединения для людей и ботов.

Аутентификация (cookie / токен) выполняется в роутах; сюда приходит уже
готовый Account, а дальше логика чата и действий одинакова.
"""

import asyncio
import json
import logging
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from matrixapi.actions.registry import run_action
from matrixapi.db.models import Account
from matrixapi.intents.base import Intent, IntentContext, Reply
from matrixapi.intents.slash import SLASH_RESOLVER
from matrixapi.realtime.connection import Connection
from matrixapi.realtime.turn_events import announce_turn
from matrixapi.schemas.ws import (
    account_public,
    error_event,
    exit_public,
    hello_event,
    message_public,
    notice_event,
    presence_event,
    turn_public,
)
from matrixapi.services.auth import get_account
from matrixapi.services.chat import (
    ChatError,
    create_message,
    normalize_comment,
    normalize_outgoing,
)
from matrixapi.services.turns import TurnRepository

logger = logging.getLogger(__name__)

CLOSE_NO_LOCATION = 4400


async def serve_connection(websocket: WebSocket, account: Account) -> None:
    """Принимает соединение, шлёт hello и крутит receive-цикл до отключения."""
    app = websocket.app
    world = app.state.world
    location = world.get(account.current_location_slug)
    if location is None:
        await websocket.close(code=CLOSE_NO_LOCATION, reason="Нет локации")
        return

    await websocket.accept()

    hub = app.state.hub
    turns = app.state.turns
    connection = Connection(
        websocket=websocket, account=account, location=location.slug
    )
    exits = [exit_public(world, edge) for edge in world.exits(location.slug)]

    await hub.connect(connection)
    turns.join(location.slug, account)
    await _persist_turn(app, location.slug, turns)
    try:
        snapshot = turns.snapshot(location.slug)
        await hub.send(
            connection,
            hello_event(
                account,
                location,
                hub.occupants(location.slug),
                exits,
                turn=turn_public(snapshot) if snapshot is not None else None,
            ),
        )
        await hub.broadcast(
            location.slug,
            presence_event(location.slug, hub.occupants(location.slug)),
        )
        await announce_turn(hub, turns, location.slug)
        await _receive_loop(connection)
    except WebSocketDisconnect:
        pass
    finally:
        # Уборку выполняем отдельной задачей: при отмене receive-цикла
        # (например, при закрытии сокета во время shutdown) SQLAlchemy не
        # должна получить CancelledError посреди работы с соединением.
        cleanup_task = asyncio.create_task(
            _cleanup_connection(app, hub, turns, connection)
        )
        cancelled: asyncio.CancelledError | None = None
        while True:
            try:
                await asyncio.shield(cleanup_task)
                break
            except asyncio.CancelledError as exc:
                cancelled = exc
                if cleanup_task.done():
                    break
        if cancelled is not None:
            cleanup_task.result()
            raise cancelled


async def _cleanup_connection(app, hub, turns, connection: Connection) -> None:
    """Удаляет соединение из комнаты и обновляет очередь и presence."""
    await hub.disconnect(connection)
    location_slug = connection.location
    account_id = connection.account.id
    still_online = any(
        occupant.id == account_id for occupant in hub.occupants(location_slug)
    )
    left = not still_online and turns.leave(location_slug, account_id)
    if left:
        await _persist_turn(app, location_slug, turns)
    await hub.broadcast(
        location_slug,
        presence_event(location_slug, hub.occupants(location_slug)),
    )
    if left:
        await announce_turn(hub, turns, location_slug)


async def _persist_turn(app, location: str, turns) -> None:
    """Сохраняет состояние хода локации в БД (или удаляет, если пусто)."""
    async with app.state.session_factory() as session:
        data = turns.get_persistable(location)
        if data is None:
            await TurnRepository.delete(session, location)
        else:
            await TurnRepository.save(
                session,
                location,
                order=data["order"],
                index=data["index"],
                deadline=data["deadline"],
                skipped=set(data["skipped"]),
                generation=data["generation"],
            )
        await session.commit()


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
        elif event_type in ("say", "emote", "comment"):
            await _handle_message(
                connection,
                data,
                force_kind="emote" if event_type == "emote" else None,
                force_comment=event_type == "comment",
            )
        elif event_type == "skip":
            await _handle_skip(connection)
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
        elif event_type == "profile":
            await _handle_profile(connection, data)
        else:
            await _error(
                connection, "unknown_event", f"Неизвестный тип события: {event_type!r}"
            )


async def _handle_message(
    connection: Connection,
    data: dict,
    *,
    force_kind: str | None,
    force_comment: bool = False,
) -> None:
    app = connection.websocket.app
    settings = app.state.settings
    hub = app.state.hub
    turns = app.state.turns
    location = connection.location

    text = data.get("text")
    if not isinstance(text, str):
        await hub.send(
            connection, error_event("bad_message", "Поле text должно быть строкой")
        )
        return

    stripped = text.strip()
    if force_comment or stripped.startswith("//"):
        try:
            kind, clean = (
                "comment",
                normalize_comment(text, settings.message_max_length),
            )
        except ChatError as exc:
            await hub.send(connection, error_event(exc.code, str(exc)))
            return
    elif force_kind is None and stripped.startswith("/"):
        await _handle_command(connection, text)
        return
    else:
        try:
            kind, clean = normalize_outgoing(text, settings.message_max_length)
        except ChatError as exc:
            await hub.send(connection, error_event(exc.code, str(exc)))
            return
        if force_kind:
            kind = force_kind

    if kind in ("say", "emote"):
        if await turns.refresh(location):
            await _persist_turn(app, location, turns)
        if not turns.allowed(location, connection.account.id):
            snapshot = turns.snapshot(location)
            current_name = (
                snapshot.current.display_name
                if snapshot is not None and snapshot.current is not None
                else "кто-то другой"
            )
            await hub.send(
                connection,
                error_event(
                    "not_your_turn",
                    f"Сейчас не ваш ход. Ходит {current_name}.",
                ),
            )
            return

    async with app.state.session_factory() as session:
        message = await create_message(
            session,
            location=location,
            author=connection.account,
            kind=kind,
            text=clean,
        )
    if kind in ("say", "emote"):
        turns.consume(location, connection.account.id)
        await _persist_turn(app, location, turns)
    await hub.broadcast(
        location,
        {"type": "message", "message": message_public(message)},
    )
    if kind in ("say", "emote"):
        await announce_turn(hub, turns, location)


async def _handle_skip(connection: Connection) -> None:
    app = connection.websocket.app
    hub = app.state.hub
    turns = app.state.turns
    location = connection.location

    if await turns.refresh(location):
        await _persist_turn(app, location, turns)
    snapshot = turns.snapshot(location)
    if snapshot is None or snapshot.free or snapshot.current is None:
        await hub.send(
            connection,
            error_event("no_turn", "Сейчас свободный ход — пропускать нечего."),
        )
        return
    if snapshot.current.id != connection.account.id:
        await hub.send(
            connection,
            error_event(
                "not_your_turn",
                f"Сейчас не ваш ход. Ходит {snapshot.current.display_name}.",
            ),
        )
        return
    if not turns.skip_current(location):
        await hub.send(connection, error_event("no_turn", "Пропускать нечего."))
        return
    await _persist_turn(app, location, turns)
    await announce_turn(hub, turns, location)


async def _handle_profile(connection: Connection, data: dict) -> None:
    app = connection.websocket.app
    req_id = data.get("id")
    account_id = data.get("account_id")
    handle = data.get("handle")
    async with app.state.session_factory() as session:
        account = await get_account(session, account_id=account_id, handle=handle)
    reply: dict[str, Any] = {"type": "profile", "id": req_id}
    if account is not None:
        reply["account"] = account_public(account)
    else:
        reply["account"] = None
    await connection.websocket.send_json(reply)


async def _handle_command(connection: Connection, text: str) -> None:
    app = connection.websocket.app
    hub = app.state.hub
    async with app.state.session_factory() as session:
        resolution = await SLASH_RESOLVER.resolve(
            text,
            IntentContext(
                session=session,
                account=connection.account,
                world=app.state.world,
            ),
        )
    if isinstance(resolution, Reply):
        await hub.send(connection, notice_event(resolution.text))
    elif isinstance(resolution, Intent):
        await run_action(connection, resolution.action, resolution.payload)


async def _error(connection: Connection, code: str, message: str) -> None:
    await connection.websocket.app.state.hub.send(
        connection, error_event(code, message)
    )
