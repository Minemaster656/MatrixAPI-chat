import asyncio
import hashlib
import json
import socket
import sqlite3

import uvicorn
from websockets.asyncio.server import serve

import matrixapibot as mxb
from matrixapi.main import create_app

BOT_SELF = {
    "id": 5,
    "kind": "bot",
    "handle": "echo",
    "display_name": "Эхо",
    "avatar_url": None,
    "accent_color": "#33aa55",
}
ALICE = {
    "id": 2,
    "kind": "human",
    "handle": "alice",
    "display_name": "Алиса",
    "avatar_url": "/avatars/alice.webp",
    "accent_color": "#aa5533",
}
SQUARE = {
    "slug": "square",
    "name": "Площадь",
    "icon": "🏙",
    "gradient_from": "#2771b6",
    "gradient_to": "#8246a8",
    "accent_color": "#533483",
    "text_color": "#ffffff",
}
TAVERN = {
    "slug": "tavern",
    "name": "Таверна",
    "icon": "🍺",
    "gradient_from": "#6b3f1d",
    "gradient_to": "#2b1608",
    "accent_color": "#c98b3a",
    "text_color": "#f5e6d3",
}
HELLO = {
    "type": "hello",
    "self": BOT_SELF,
    "location": SQUARE,
    "occupants": [BOT_SELF, ALICE],
    "exits": [{"slug": "tavern", "name": "Таверна", "icon": "🍺", "label": "дверь"}],
}


def message_event(msg_id: int, kind: str, text: str, author: dict | None) -> dict:
    return {
        "type": "message",
        "message": {
            "id": msg_id,
            "location": "square",
            "kind": kind,
            "text": text,
            "created_at": "2026-12-19T12:00:00Z",
            "author": author,
        },
    }


async def wait_event(event: asyncio.Event, timeout: float = 3.0) -> None:
    await asyncio.wait_for(event.wait(), timeout)


async def test_ready_state_and_send_methods():
    sent: list[dict] = []
    paths: list[str] = []
    actions_done = asyncio.Event()

    async def handler(ws):
        paths.append(ws.request.path)
        assert ws.request.headers.get("Authorization") == "Bearer mtx_test"
        await ws.send(json.dumps(HELLO))
        for _ in range(3):
            sent.append(json.loads(await ws.recv()))
        actions_done.set()
        await ws.wait_closed()

    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        bot = mxb.Bot(f"ws://127.0.0.1:{port}/ws/bot", "mtx_test")
        await bot.start()
        try:
            me = await bot.wait_until_ready(timeout=3)
            assert isinstance(me, mxb.Me)
            assert me.handle == "echo" and me.kind == "bot"
            assert bot.whereami().slug == "square"
            room = bot.look()
            assert room is not None
            assert {o.handle for o in room.occupants} == {"echo", "alice"}
            assert [exit_.slug for exit_ in room.exits] == ["tavern"]
            assert room.exits[0].label == "дверь"

            await bot.say("привет")
            await bot.emote("машет рукой")
            await bot.move("tavern")
            await wait_event(actions_done)
            assert sent == [
                {"type": "say", "text": "привет"},
                {"type": "emote", "text": "машет рукой"},
                {"type": "action", "action": "move", "target": "tavern"},
            ]
            assert paths == ["/ws/bot"]
        finally:
            await bot.close()


async def test_message_emote_handlers_and_message_methods():
    messages: list[mxb.Message] = []
    emotes: list[mxb.Message] = []
    moved_events: list[mxb.Moved] = []
    got_messages = asyncio.Event()
    got_emote = asyncio.Event()
    sent: list[dict] = []
    actions_done = asyncio.Event()

    async def handler(ws):
        await ws.send(json.dumps(HELLO))
        await ws.send(
            json.dumps(message_event(10, "say", "привет. *осматривается*", ALICE))
        )
        await ws.send(json.dumps(message_event(11, "emote", "потягивается", ALICE)))
        for _ in range(3):
            sent.append(json.loads(await ws.recv()))
        actions_done.set()
        await ws.send(
            json.dumps(
                {
                    "type": "moved",
                    "location": TAVERN,
                    "occupants": [BOT_SELF],
                    "exits": [
                        {
                            "slug": "square",
                            "name": "Площадь",
                            "icon": "🏙",
                            "label": "дверь",
                        }
                    ],
                }
            )
        )
        await ws.wait_closed()

    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        bot = mxb.Bot(f"ws://127.0.0.1:{port}/ws/bot", "mtx_test")

        def on_message(msg: mxb.Message):
            messages.append(msg)
            if len(messages) == 2:
                got_messages.set()

        async def on_message_async(msg: mxb.Message):
            # Асинхронные обработчики поддерживаются наравне с обычными функциями.
            if "привет" in msg.text and msg.author is not None:
                assert msg.reply_to.handle == "alice"
                await msg.send("привет. *осматривается*")
                await msg.emote("машет рукой")
                await msg.move("tavern")

        async def on_emote(msg: mxb.Message):
            emotes.append(msg)
            got_emote.set()

        def on_moved(moved: mxb.Moved):
            moved_events.append(moved)

        bot.on_message(on_message)
        bot.on_message(on_message_async)
        bot.on_emote(on_emote)
        bot.on_moved(on_moved)

        await bot.start()
        try:
            await bot.wait_until_ready(timeout=3)
            await wait_event(got_messages)
            await wait_event(got_emote)
            await wait_event(actions_done)
            assert [m.text for m in messages] == [
                "привет. *осматривается*",
                "потягивается",
            ]
            assert messages[0].kind == "say"
            assert messages[0].reply_to is not None
            assert messages[0].reply_to.handle == "alice"
            assert messages[0].created_at is not None
            assert messages[0].created_at.year == 2026
            assert [m.text for m in emotes] == ["потягивается"]
            assert sent == [
                {"type": "say", "text": "привет. *осматривается*"},
                {"type": "emote", "text": "машет рукой"},
                {"type": "action", "action": "move", "target": "tavern"},
            ]
            await asyncio.sleep(0.05)
            assert len(moved_events) == 1
            assert bot.whereami().slug == "tavern"
            assert [e.slug for e in bot.look().exits] == ["square"]
        finally:
            await bot.close()


async def test_profile_lookup_by_handle_and_by_id():
    received: list[dict] = []

    async def handler(ws):
        await ws.send(json.dumps(HELLO))
        while True:
            raw = await ws.recv()
            data = json.loads(raw)
            received.append(data)
            req_id = data.get("id")
            if data.get("type") == "profile":
                if data.get("handle") == "alice":
                    await ws.send(
                        json.dumps({"type": "profile", "id": req_id, "account": ALICE})
                    )
                elif data.get("account_id") == 2:
                    await ws.send(
                        json.dumps({"type": "profile", "id": req_id, "account": ALICE})
                    )
                else:
                    await ws.send(
                        json.dumps({"type": "profile", "id": req_id, "account": None})
                    )

    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        bot = mxb.Bot(f"ws://127.0.0.1:{port}/ws/bot", "mtx_test")
        await bot.start()
        try:
            await bot.wait_until_ready(timeout=3)

            alice_by_handle = await bot.profile(handle="alice", timeout=3)
            assert alice_by_handle is not None
            assert alice_by_handle.handle == "alice"
            assert alice_by_handle.display_name == "Алиса"
            assert alice_by_handle.bio == ""

            alice_by_id = await bot.profile(account_id=2, timeout=3)
            assert alice_by_id is not None
            assert alice_by_id.id == 2

            missing = await bot.profile(handle="nope", timeout=3)
            assert missing is None

            # Оба идентификатора сразу — ошибка валидации клиента.
            try:
                await bot.profile(account_id=2, handle="alice")
            except ValueError:
                pass
            else:
                raise AssertionError("ожидалась ошибка при двух идентификаторах")

            assert any(d["type"] == "profile" for d in received)
        finally:
            await bot.close()


async def test_presence_notice_error_and_event_decorator():
    presence_events: list[mxb.Presence] = []
    notices: list[mxb.Notice] = []
    errors: list[mxb.ServerError] = []
    ready: list[mxb.Me] = []
    done = asyncio.Event()

    async def handler(ws):
        await ws.send(json.dumps(HELLO))
        await ws.send(
            json.dumps(
                {
                    "type": "presence",
                    "location": "square",
                    "occupants": [BOT_SELF],
                }
            )
        )
        await ws.send(json.dumps({"type": "notice", "text": "Выходы: tavern"}))
        await ws.send(
            json.dumps({"type": "error", "code": "no_exit", "message": "Нет выхода"})
        )
        await ws.wait_closed()

    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        bot = mxb.Bot(f"ws://127.0.0.1:{port}/ws/bot", "mtx_test")

        @bot.event
        async def on_ready(me: mxb.Me):
            ready.append(me)

        @bot.on_presence
        async def on_presence(presence: mxb.Presence):
            presence_events.append(presence)

        @bot.on_notice
        async def on_notice(notice: mxb.Notice):
            notices.append(notice)

        @bot.on_error
        async def on_error(error: mxb.ServerError):
            errors.append(error)
            done.set()

        await bot.start()
        try:
            await wait_event(done)
            await asyncio.sleep(0.05)
            assert [m.handle for m in ready] == ["echo"]
            assert presence_events[0].location == "square"
            assert [o.handle for o in bot.occupants] == ["echo"]
            assert [n.text for n in notices] == ["Выходы: tavern"]
            assert errors[0].code == "no_exit"
            assert errors[0].message == "Нет выхода"
        finally:
            await bot.close()


async def test_reconnect_with_backoff_and_disconnect_handler():
    connections = 0
    ready_count = 0
    disconnects: list[mxb.Disconnect] = []
    second_ready = asyncio.Event()

    async def handler(ws):
        nonlocal connections
        connections += 1
        await ws.send(json.dumps(HELLO))
        if connections == 1:
            await asyncio.sleep(0.05)
            await ws.close(code=1012, reason="restart")
            return
        await ws.wait_closed()

    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        bot = mxb.Bot(
            f"ws://127.0.0.1:{port}/ws/bot",
            "mtx_test",
            reconnect_delay=0.05,
            max_reconnect_delay=0.2,
        )

        @bot.event
        async def on_ready(me: mxb.Me):
            nonlocal ready_count
            ready_count += 1
            if ready_count == 2:
                second_ready.set()

        @bot.on_disconnect
        async def on_disconnect(info: mxb.Disconnect):
            disconnects.append(info)

        await bot.start()
        try:
            await wait_event(second_ready)
            assert connections == 2
            assert ready_count == 2
            assert len(disconnects) == 1
            assert disconnects[0].code == 1012
            assert "restart" in disconnects[0].reason
        finally:
            await bot.close()


async def test_unauthorized_close_is_fatal():
    connections = 0
    errors: list[mxb.ServerError] = []
    disconnects: list[mxb.Disconnect] = []
    done = asyncio.Event()

    async def handler(ws):
        nonlocal connections
        connections += 1
        await ws.close(code=4401, reason="Невалидный токен")

    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        bot = mxb.Bot(
            f"ws://127.0.0.1:{port}/ws/bot",
            "mtx_bad",
            reconnect_delay=0.05,
        )

        @bot.on_error
        async def on_error(error: mxb.ServerError):
            errors.append(error)

        @bot.on_disconnect
        async def on_disconnect(info: mxb.Disconnect):
            disconnects.append(info)
            done.set()

        await bot.start()
        try:
            await wait_event(done)
            await asyncio.sleep(0.15)
            assert connections == 1
            assert errors and errors[0].code == "unauthorized"
            assert disconnects and disconnects[0].code == 4401
        finally:
            await bot.close()


async def test_turn_events_and_my_turn_handler():
    def turn_payload(current, remaining, location="square"):
        return {
            "location": location,
            "order": [BOT_SELF, ALICE],
            "current": current,
            "free": False,
            "deadline": "2026-12-19T12:05:00Z",
            "remaining": remaining,
        }

    turns_seen: list[mxb.Turn] = []
    my_turns: list[mxb.Turn] = []
    moved_seen: list[mxb.Moved] = []
    sent: list[dict] = []
    sent_done = asyncio.Event()
    hello = {**HELLO, "turn": turn_payload(BOT_SELF, 300.0)}

    async def handler(ws):
        await ws.send(json.dumps(hello))
        await ws.send(json.dumps({"type": "turn", "turn": turn_payload(ALICE, 250.0)}))
        await ws.send(
            json.dumps({"type": "turn", "turn": turn_payload(BOT_SELF, 200.0)})
        )
        await ws.send(
            json.dumps(
                {
                    "type": "moved",
                    "location": TAVERN,
                    "occupants": [BOT_SELF],
                    "exits": [
                        {
                            "slug": "square",
                            "name": "Площадь",
                            "icon": "🏙",
                            "label": "дверь",
                        }
                    ],
                    "turn": {
                        "location": "tavern",
                        "order": [BOT_SELF],
                        "current": BOT_SELF,
                        "free": False,
                        "deadline": "2026-12-19T12:10:00Z",
                        "remaining": 290.0,
                    },
                }
            )
        )
        for _ in range(2):
            sent.append(json.loads(await ws.recv()))
        sent_done.set()
        await ws.wait_closed()

    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        bot = mxb.Bot(f"ws://127.0.0.1:{port}/ws/bot", "mtx_test")

        @bot.on_turn
        async def on_turn(turn: mxb.Turn):
            turns_seen.append(turn)

        @bot.on_my_turn
        async def on_my_turn(turn: mxb.Turn):
            my_turns.append(turn)

        @bot.on_moved
        async def on_moved(moved: mxb.Moved):
            moved_seen.append(moved)

        await bot.start()
        try:
            await bot.wait_until_ready(timeout=3)
            for _ in range(100):
                if len(turns_seen) >= 4:
                    break
                await asyncio.sleep(0.01)
            assert len(turns_seen) == 4
            assert [turn.current.handle for turn in turns_seen] == [
                "echo",
                "alice",
                "echo",
                "echo",
            ]
            assert [turn.is_mine for turn in turns_seen] == [True, False, True, True]
            assert turns_seen[0].remaining == 300.0
            assert turns_seen[0].deadline is not None
            assert turns_seen[0].deadline.year == 2026
            assert [turn.is_mine for turn in my_turns] == [True, True, True]
            assert [m.location.slug for m in moved_seen] == ["tavern"]
            assert bot.turn is not None
            assert bot.turn.location == "tavern"
            assert [a.handle for a in bot.turn.order] == ["echo"]
            assert bot.turn.is_mine is True

            await bot.comment("оос заметка")
            standalone = mxb.Message(id=1, location="square", kind="say", text="x", bot=bot)
            await standalone.comment("ещё заметка")
            await wait_event(sent_done)
            assert sent == [
                {"type": "comment", "text": "оос заметка"},
                {"type": "comment", "text": "ещё заметка"},
            ]
        finally:
            await bot.close()


async def test_integration_with_matrixapi_server(migrated):
    """Реальный сервер MatrixAPI: бот подключается по токену, шлёт say/emote/move."""
    token = "mtx_integration_token_1234567890"
    token_hash = hashlib.sha256(token.encode()).hexdigest()

    app = create_app()
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    port = sock.getsockname()[1]

    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="on"))
    server_task = asyncio.create_task(server.serve(sockets=[sock]))
    for _ in range(200):
        if server.started:
            break
        await asyncio.sleep(0.01)
    assert server.started, "uvicorn не запустился"

    db_path = migrated.data_dir / "matrixapi.db"
    db = sqlite3.connect(db_path)
    try:
        db.execute(
            "INSERT INTO accounts (kind, handle, display_name, bio, accent_color,"
            " current_location_slug, password_hash)"
            " VALUES ('human', 'dev', 'Разработчик', '', '#533483', 'square', 'x')"
        )
        dev_id = db.execute("SELECT id FROM accounts WHERE handle = 'dev'").fetchone()[
            0
        ]
        db.execute(
            "INSERT INTO accounts (kind, handle, display_name, bio, accent_color,"
            " current_location_slug, developer_id, token_hash)"
            " VALUES ('bot', 'echo', 'Эхо', '', '#33aa55', 'square', ?, ?)",
            (dev_id, token_hash),
        )
        db.commit()
    finally:
        db.close()

    bot = mxb.Bot(f"ws://127.0.0.1:{port}/ws/bot", token)
    messages: list[mxb.Message] = []
    moved = asyncio.Event()
    moved_events: list[mxb.Moved] = []
    my_turns: list[mxb.Turn] = []
    message_event_seen = asyncio.Event()

    @bot.on_message
    async def on_message(msg: mxb.Message):
        messages.append(msg)
        message_event_seen.set()

    @bot.on_moved
    async def on_moved(event: mxb.Moved):
        moved_events.append(event)
        moved.set()

    @bot.on_my_turn
    async def on_my_turn(turn: mxb.Turn):
        my_turns.append(turn)

    try:
        await bot.start()
        me = await bot.wait_until_ready(timeout=5)
        assert me.kind == "bot" and me.handle == "echo"
        assert bot.whereami().slug == "square"
        for _ in range(100):
            if my_turns:
                break
            await asyncio.sleep(0.01)
        assert my_turns and my_turns[0].is_mine is True

        await bot.say("привет. *осматривается*")
        await asyncio.wait_for(message_event_seen.wait(), 5)
        assert messages[-1].kind == "say"
        assert messages[-1].author is not None
        assert messages[-1].author.handle == "echo"
        assert messages[-1].text == "привет. *осматривается*"

        await bot.emote("машет рукой")
        for _ in range(100):
            if messages[-1].kind == "emote":
                break
            await asyncio.sleep(0.02)
        assert messages[-1].kind == "emote"
        assert messages[-1].text == "машет рукой"

        await bot.move("tavern")
        await asyncio.wait_for(moved.wait(), 5)
        assert moved_events[0].location.slug == "tavern"
        assert bot.whereami().slug == "tavern"

        db = sqlite3.connect(db_path)
        try:
            location_slug = db.execute(
                "SELECT current_location_slug FROM accounts WHERE handle = 'echo'"
            ).fetchone()[0]
            rows = db.execute(
                "SELECT kind, text FROM messages"
                " WHERE author_id = (SELECT id FROM accounts WHERE handle = 'echo')"
                " ORDER BY id"
            ).fetchall()
        finally:
            db.close()
        assert location_slug == "tavern"
        assert rows == [("say", "привет. *осматривается*"), ("emote", "машет рукой")]
    finally:
        await bot.close()
        server.should_exit = True
        await asyncio.wait_for(server_task, 10)
        sock.close()
