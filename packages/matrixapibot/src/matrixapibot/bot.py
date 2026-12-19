"""Клиент MatrixAPI-бота: одно WebSocket-соединение, диспетчер, авто-reconnect."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
from collections.abc import Callable
from typing import Any

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus, WebSocketException

from .types import (
    Account,
    Disconnect,
    Exit,
    Location,
    Me,
    Message,
    Moved,
    Notice,
    Presence,
    Room,
    ServerError,
    Turn,
    parse_datetime,
)

logger = logging.getLogger("matrixapibot")

CLOSE_UNAUTHORIZED = 4401
OUTBOX_SIZE = 256


class Bot:
    """Асинхронный клиент бота MatrixAPI.

    Минимальный пример::

        bot = matrixapibot.Bot("ws://localhost:33217/ws/bot", token)

        @bot.event
        async def on_ready(me): ...

        @bot.on_message
        async def on_message(msg):
            await msg.send("привет. *осматривается*")

        bot.run()
    """

    def __init__(
        self,
        url: str,
        token: str,
        *,
        reconnect: bool = True,
        reconnect_delay: float = 1.0,
        max_reconnect_delay: float = 30.0,
        ping_interval: float | None = 20.0,
    ) -> None:
        self.url = url
        self.token = token
        self.reconnect = reconnect
        self.reconnect_delay = reconnect_delay
        self.max_reconnect_delay = max_reconnect_delay
        self.ping_interval = ping_interval

        self.me: Me | None = None
        self.location: Location | None = None
        self.occupants: tuple[Account, ...] = ()
        self.exits: tuple[Exit, ...] = ()
        self.turn: Turn | None = None

        self._handlers: dict[str, list[Callable[..., Any]]] = {}
        self._outbox: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=OUTBOX_SIZE)
        self._ws: ClientConnection | None = None
        self._runner: asyncio.Task[None] | None = None
        self._writer: asyncio.Task[None] | None = None
        self._closing = False
        self._connected = asyncio.Event()
        self._stopped = asyncio.Event()
        self._profile_seq: int = 0
        self._profile_pending: dict[int, asyncio.Future[Account | None]] = {}

    # --- регистрация обработчиков ---

    def event(self, func: Callable[..., Any]) -> Callable[..., Any]:
        """Декоратор для ``on_<событие>``: имя функции задаёт событие."""
        name = func.__name__
        if name.startswith("on_"):
            name = name[3:]
        self._handlers.setdefault(name, []).append(func)
        return func

    def _on(self, name: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
            self._handlers.setdefault(name, []).append(func)
            return func

        return decorator

    def on_message(self, func: Callable[..., Any]) -> Callable[..., Any]:
        return self._on("message")(func)

    def on_emote(self, func: Callable[..., Any]) -> Callable[..., Any]:
        return self._on("emote")(func)

    def on_presence(self, func: Callable[..., Any]) -> Callable[..., Any]:
        return self._on("presence")(func)

    def on_moved(self, func: Callable[..., Any]) -> Callable[..., Any]:
        return self._on("moved")(func)

    def on_turn(self, func: Callable[..., Any]) -> Callable[..., Any]:
        """Событие на любое изменение очерёдности ходов."""
        return self._on("turn")(func)

    def on_my_turn(self, func: Callable[..., Any]) -> Callable[..., Any]:
        """Событие начала хода самого бота."""
        return self._on("my_turn")(func)

    def on_notice(self, func: Callable[..., Any]) -> Callable[..., Any]:
        return self._on("notice")(func)

    def on_error(self, func: Callable[..., Any]) -> Callable[..., Any]:
        return self._on("error")(func)

    def on_disconnect(self, func: Callable[..., Any]) -> Callable[..., Any]:
        return self._on("disconnect")(func)

    # --- состояние ---

    def look(self) -> Room | None:
        """Текущая локация, обитатели и выходы (локальный снимок)."""
        if self.location is None:
            return None
        return Room(self.location, self.occupants, self.exits)

    def whereami(self) -> Location | None:
        """Текущая локация бота (или None, пока не пришёл hello)."""
        return self.location

    # --- отправка ---

    def _enqueue(self, event: dict[str, Any]) -> None:
        try:
            self._outbox.put_nowait(event)
        except asyncio.QueueFull:
            # Очередь переполнена — жертвуем самым старым событием.
            try:
                self._outbox.get_nowait()
            except asyncio.QueueEmpty:
                pass
            try:
                self._outbox.put_nowait(event)
            except asyncio.QueueFull:
                pass

    async def say(self, text: str) -> None:
        self._enqueue({"type": "say", "text": text})

    async def emote(self, text: str) -> None:
        self._enqueue({"type": "emote", "text": text})

    async def comment(self, text: str) -> None:
        self._enqueue({"type": "comment", "text": text})

    async def move(self, slug: str) -> None:
        self._enqueue({"type": "action", "action": "move", "target": slug})

    def _next_profile_seq(self) -> int:
        self._profile_seq += 1
        return self._profile_seq

    async def profile(
        self,
        *,
        account_id: int | None = None,
        handle: str | None = None,
        timeout: float | None = None,
    ) -> Account | None:
        """Запросить публичные данные профиля другого актора по ``account_id`` или ``handle``.

        Возвращает ``Account`` или ``None``, если актор не найден. Сервер отвечает
        на том же WebSocket-соединении событием ``profile``.
        """
        if (account_id is None) == (handle is None):
            raise ValueError("Нужно указать либо account_id, либо handle")
        req_id = self._next_profile_seq()
        loop = asyncio.get_running_loop()
        future: asyncio.Future[Account | None] = loop.create_future()
        self._profile_pending[req_id] = future
        payload: dict[str, Any] = {"type": "profile", "id": req_id}
        if account_id is not None:
            payload["account_id"] = account_id
        else:
            payload["handle"] = handle
        self._enqueue(payload)
        try:
            if timeout is not None:
                return await asyncio.wait_for(future, timeout)
            return await future
        finally:
            self._profile_pending.pop(req_id, None)

    # --- жизненный цикл ---

    async def start(self) -> None:
        """Запускает фоновую задачу подключения и возвращает управление."""
        if self._runner is not None and not self._runner.done():
            return
        self._closing = False
        self._connected.clear()
        self._stopped.clear()
        self._runner = asyncio.create_task(
            self._connection_loop(), name="matrixapibot-runner"
        )

    async def wait_until_ready(self, timeout: float | None = None) -> Me:
        """Ждёт hello от сервера и возвращает аккаунт бота."""
        await asyncio.wait_for(self._connected.wait(), timeout)
        assert self.me is not None
        return self.me

    async def close(self) -> None:
        """Закрывает соединение и останавливает фоновые задачи."""
        self._closing = True
        ws = self._ws
        if ws is not None:
            try:
                await ws.close(code=1000, reason="closed by client")
            except Exception:
                pass

        current = asyncio.current_task()
        tasks = [
            task
            for task in (self._writer, self._runner)
            if task is not None and task is not current
        ]
        for task in tasks:
            task.cancel()
        for task in tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass

        if self._runner is not current:
            self._runner = None
        if self._writer is not current:
            self._writer = None
        self._ws = None
        self._connected.clear()
        self._stopped.set()

    def run(self) -> None:
        """Блокирующий запуск бота (создаёт свой event loop)."""
        try:
            asyncio.run(self._run_forever())
        except KeyboardInterrupt:
            pass

    async def _run_forever(self) -> None:
        await self.start()
        try:
            await self._stopped.wait()
        finally:
            await self.close()

    # --- сеть ---

    async def _connection_loop(self) -> None:
        delay = self.reconnect_delay
        try:
            while not self._closing:
                close_code: int | None = None
                close_reason = ""
                fatal = False
                was_ready = False
                try:
                    async with connect(
                        self.url,
                        additional_headers={"Authorization": f"Bearer {self.token}"},
                        ping_interval=self.ping_interval,
                        proxy=None,
                        max_size=None,
                    ) as ws:
                        self._ws = ws
                        writer = asyncio.create_task(
                            self._writer_loop(ws), name="matrixapibot-writer"
                        )
                        self._writer = writer
                        try:
                            async for raw in ws:
                                text = (
                                    raw.decode("utf-8", "replace")
                                    if isinstance(raw, bytes)
                                    else raw
                                )
                                await self._handle_text(text)
                                if self._connected.is_set():
                                    was_ready = True
                                    delay = self.reconnect_delay
                        finally:
                            close_code = ws.close_code
                            close_reason = ws.close_reason or ""
                            writer.cancel()
                            if writer is not asyncio.current_task():
                                try:
                                    await writer
                                except asyncio.CancelledError, Exception:
                                    pass
                            self._writer = None
                            self._ws = None
                except asyncio.CancelledError:
                    raise
                except InvalidStatus as exc:
                    status_code = exc.response.status_code
                    if status_code in (401, 403):
                        fatal = True
                        error = ServerError(
                            "unauthorized",
                            f"Сервер отклонил подключение (HTTP {status_code})",
                        )
                    elif 400 <= status_code < 500:
                        fatal = True
                        error = ServerError(
                            "client_error",
                            f"Сервер вернул HTTP {status_code} при подключении — проверьте URL и токен",
                        )
                    else:
                        close_reason = f"HTTP {status_code}"
                except (OSError, WebSocketException, asyncio.TimeoutError) as exc:
                    close_reason = str(exc) or type(exc).__name__
                except Exception as exc:
                    logger.debug("Ошибка соединения бота: %s", exc)
                    close_reason = str(exc) or type(exc).__name__

                if self._closing:
                    break

                if not fatal and close_code == CLOSE_UNAUTHORIZED:
                    fatal = True
                    error = ServerError("unauthorized", "Невалидный токен бота")
                if fatal:
                    self._connected.clear()
                    await self._dispatch("error", error)
                    await self._dispatch(
                        "disconnect", Disconnect(close_code, error.message)
                    )
                    break

                self._connected.clear()
                reason = close_reason or (
                    f"код {close_code}"
                    if close_code is not None
                    else "соединение закрыто"
                )
                await self._dispatch("disconnect", Disconnect(close_code, reason))
                if not self.reconnect:
                    break
                try:
                    await asyncio.sleep(delay)
                except asyncio.CancelledError:
                    raise
                delay = min(delay * 2, self.max_reconnect_delay)
                _ = was_ready
        finally:
            self._connected.clear()
            self._stopped.set()

    async def _writer_loop(self, ws: ClientConnection) -> None:
        try:
            while True:
                event = await self._outbox.get()
                try:
                    await ws.send(json.dumps(event, ensure_ascii=False))
                except ConnectionClosed:
                    # Соединение умерло до отправки — вернём событие в очередь.
                    self._enqueue(event)
                    return
        except asyncio.CancelledError:
            raise

    async def _handle_text(self, raw: str) -> None:
        try:
            data = json.loads(raw)
        except ValueError:
            await self._dispatch(
                "error", ServerError("bad_json", "Сервер прислал не JSON")
            )
            return
        if not isinstance(data, dict):
            return

        event_type = data.get("type")
        try:
            if event_type == "hello":
                self.me = Account.from_public(data.get("self") or {})
                self.location = Location.from_public(data.get("location") or {})
                self.occupants = tuple(
                    Account.from_public(item) for item in data.get("occupants") or ()
                )
                self.exits = tuple(
                    Exit.from_public(item) for item in data.get("exits") or ()
                )
                self.turn = self._parse_turn(data.get("turn"))
                self._connected.set()
                await self._dispatch("ready", self.me)
                if self.turn is not None:
                    await self._dispatch_turn(self.turn)
            elif event_type == "message":
                payload = data.get("message") or {}
                author_data = payload.get("author")
                message = Message(
                    id=int(payload.get("id", 0)),
                    location=str(payload.get("location", "")),
                    kind=str(payload.get("kind", "say")),
                    text=str(payload.get("text", "")),
                    created_at=parse_datetime(payload.get("created_at")),
                    author=Account.from_public(author_data)
                    if isinstance(author_data, dict)
                    else None,
                    bot=self,
                )
                await self._dispatch("message", message)
                if message.kind == "emote":
                    await self._dispatch("emote", message)
            elif event_type == "presence":
                location = str(data.get("location", ""))
                occupants = tuple(
                    Account.from_public(item) for item in data.get("occupants") or ()
                )
                if self.location is not None and self.location.slug == location:
                    self.occupants = occupants
                await self._dispatch(
                    "presence", Presence(location=location, occupants=occupants)
                )
            elif event_type == "moved":
                location = Location.from_public(data.get("location") or {})
                occupants = tuple(
                    Account.from_public(item) for item in data.get("occupants") or ()
                )
                exits = tuple(
                    Exit.from_public(item) for item in data.get("exits") or ()
                )
                self.location = location
                self.occupants = occupants
                self.exits = exits
                turn = self._parse_turn(data.get("turn"))
                if turn is not None:
                    self.turn = turn
                await self._dispatch("moved", Moved(location, occupants, exits))
                if turn is not None:
                    await self._dispatch_turn(turn)
            elif event_type == "turn":
                turn = self._parse_turn(data.get("turn"))
                if turn is not None:
                    self.turn = turn
                    await self._dispatch_turn(turn)
            elif event_type == "notice":
                await self._dispatch("notice", Notice(str(data.get("text", ""))))
            elif event_type == "profile":
                req_id = data.get("id")
                future = (
                    self._profile_pending.pop(req_id, None)
                    if req_id is not None
                    else None
                )
                account_data = data.get("account")
                account = (
                    Account.from_public(account_data)
                    if isinstance(account_data, dict)
                    else None
                )
                if future is not None and not future.done():
                    future.set_result(account)
            elif event_type == "error":
                await self._dispatch(
                    "error",
                    ServerError(
                        str(data.get("code", "error")),
                        str(data.get("message", "")),
                    ),
                )
            elif event_type == "pong":
                pass
            else:
                logger.debug("Неизвестное событие от сервера: %r", event_type)
        except (KeyError, TypeError, ValueError) as exc:
            logger.debug("Не удалось разобрать событие %r: %s", event_type, exc)
            await self._dispatch(
                "error",
                ServerError("bad_event", f"Некорректное событие: {event_type!r}"),
            )

    async def _dispatch(self, name: str, payload: Any) -> None:
        for handler in list(self._handlers.get(name, ())):
            try:
                result = handler(payload)
                if inspect.isawaitable(result):
                    await result
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Ошибка в обработчике события %s", name)

    def _parse_turn(self, payload: Any) -> Turn | None:
        if not isinstance(payload, dict):
            return None
        order = tuple(Account.from_public(item) for item in payload.get("order") or ())
        current_data = payload.get("current")
        current = (
            Account.from_public(current_data)
            if isinstance(current_data, dict)
            else None
        )
        remaining = payload.get("remaining")
        return Turn(
            location=str(payload.get("location", "")),
            order=order,
            current=current,
            free=bool(payload.get("free", False)),
            deadline=parse_datetime(payload.get("deadline")),
            remaining=float(remaining) if isinstance(remaining, (int, float)) else None,
            is_mine=bool(
                self.me is not None and current is not None and current.id == self.me.id
            ),
        )

    async def _dispatch_turn(self, turn: Turn) -> None:
        await self._dispatch("turn", turn)
        if turn.is_mine:
            await self._dispatch("my_turn", turn)
