import asyncio
import sqlite3
import time
from contextlib import ExitStack
from types import SimpleNamespace

from matrixapi.realtime.turns import TurnManager


def acc(account_id: int):
    return SimpleNamespace(id=account_id)


def ids(snapshot) -> list[int]:
    return [account.id for account in snapshot.order]


def expect(ws, event_type: str) -> dict:
    while True:
        event = ws.receive_json()
        if event["type"] == event_type:
            return event


def db_exec(settings, sql: str, params=()) -> None:
    path = settings.data_dir / "matrixapi.db"
    con = sqlite3.connect(path)
    try:
        con.execute(sql, params)
        con.commit()
    finally:
        con.close()


def db_rows(settings, sql: str, params=()) -> list[tuple]:
    path = settings.data_dir / "matrixapi.db"
    con = sqlite3.connect(path)
    try:
        return con.execute(sql, params).fetchall()
    finally:
        con.close()


def move_to(settings, handle: str, slug: str) -> None:
    db_exec(
        settings,
        "UPDATE accounts SET current_location_slug = ? WHERE handle = ?",
        (slug, handle),
    )


# --- unit: TurnManager ---


async def test_join_appends_and_ignores_duplicates():
    turns = TurnManager(timeout=60)
    try:
        assert turns.join("square", acc(1)) is True
        assert turns.join("square", acc(2)) is True
        assert turns.join("square", acc(1)) is False
        assert all(turns.join("square", acc(i)) for i in (3, 4))
        snap = turns.snapshot("square")
        assert ids(snap) == [1, 2, 3, 4]
        assert snap.current.id == 1
        assert snap.free is False
        assert snap.remaining is not None and 0 < snap.remaining <= 60
        assert turns.allowed("square", 1) is True
        assert turns.allowed("square", 2) is False
    finally:
        await turns.close()


async def test_consume_advances_and_wraps():
    turns = TurnManager(timeout=60)
    try:
        turns.join("square", acc(1))
        turns.join("square", acc(2))
        assert turns.consume("square", 2) is False  # не его ход
        assert turns.consume("square", 1) is True
        assert turns.snapshot("square").current.id == 2
        assert turns.consume("square", 2) is True
        assert turns.snapshot("square").current.id == 1
        assert turns.consume("square", 999) is False
    finally:
        await turns.close()


async def test_single_participant_keeps_turn():
    turns = TurnManager(timeout=60)
    try:
        turns.join("square", acc(1))
        first_deadline = turns.snapshot("square").deadline
        assert turns.consume("square", 1) is True
        snap = turns.snapshot("square")
        assert snap.current.id == 1
        assert snap.free is False
        assert snap.deadline >= first_deadline
    finally:
        await turns.close()


async def test_skip_full_circle_opens_free_turn():
    turns = TurnManager(timeout=60)
    try:
        turns.join("square", acc(1))
        turns.join("square", acc(2))
        assert turns.skip_current("square") is True
        assert turns.snapshot("square").current.id == 2
        assert turns.skip_current("square") is True
        snap = turns.snapshot("square")
        assert snap.free is True
        assert snap.current is None
        assert snap.deadline is None
        assert snap.remaining is None
        assert turns.allowed("square", 1) is True
        assert turns.allowed("square", 2) is True
        assert turns.allowed("square", 999) is True
        # Первая реплика из свободного хода запускает очередь со следующего.
        assert turns.consume("square", 2) is True
        snap = turns.snapshot("square")
        assert snap.free is False
        assert snap.current.id == 1
        assert snap.deadline is not None
        assert turns.skip_current("square") is True
        assert turns.snapshot("square").current.id == 2
    finally:
        await turns.close()


async def test_leave_current_and_noncurrent():
    turns = TurnManager(timeout=60)
    try:
        for i in (1, 2, 3):
            turns.join("square", acc(i))
        # Ушёл не текущий — текущий тот же, индекс сдвигается.
        assert turns.leave("square", 1) is True
        snap = turns.snapshot("square")
        assert ids(snap) == [2, 3]
        assert snap.current.id == 2
        # Ушёл текущий — ход переходит следующему.
        assert turns.leave("square", 2) is True
        snap = turns.snapshot("square")
        assert ids(snap) == [3]
        assert snap.current.id == 3
        assert turns.leave("square", 3) is True
        assert turns.snapshot("square") is None
        assert turns.leave("square", 3) is False
    finally:
        await turns.close()


async def test_leave_current_last_wraps_to_first():
    turns = TurnManager(timeout=60)
    try:
        turns.join("square", acc(1))
        turns.join("square", acc(2))
        assert turns.consume("square", 1) is True  # текущий 2 (последний в списке)
        assert turns.snapshot("square").current.id == 2
        assert turns.leave("square", 2) is True
        snap = turns.snapshot("square")
        assert ids(snap) == [1]
        assert snap.current.id == 1
        assert snap.free is False
    finally:
        await turns.close()


async def test_timeout_skips_and_after_full_circle_frees():
    turns = TurnManager(timeout=0.03)
    expired: list[int] = []

    async def on_expire(location: str) -> None:
        expired.append(location)

    turns.on_expire = on_expire
    try:
        turns.join("square", acc(1))
        turns.join("square", acc(2))
        for _ in range(150):
            snap = turns.snapshot("square")
            if snap is not None and snap.free:
                break
            await asyncio.sleep(0.01)
        snap = turns.snapshot("square")
        assert snap is not None and snap.free is True
        assert snap.current is None
        assert len(expired) >= 2
        assert all(location == "square" for location in expired)
        # После свободного хода очередь снова работает.
        assert turns.consume("square", 1) is True
        assert turns.snapshot("square").free is False
    finally:
        await turns.close()


async def test_refresh_expires_overdue_turn():
    turns = TurnManager(timeout=60)
    try:
        turns.join("square", acc(1))
        turns.join("square", acc(2))
        # Имитируем просроченный дедлайн и ещё не сработавший таймер.
        turns._states["square"].deadline = time.monotonic() - 1
        turns._cancel_timer("square")
        assert await turns.refresh("square") is True
        assert turns.snapshot("square").current.id == 2
        assert await turns.refresh("square") is False
    finally:
        await turns.close()


# --- интеграция с WS ---


def test_hello_turn_and_out_of_turn_errors(register, client, migrated):
    register(handle="alice", display_name="Алиса")
    with client.websocket_connect("/ws") as alice:
        hello = expect(alice, "hello")
        turn = hello["turn"]
        assert turn["location"] == hello["location"]["slug"]
        assert [o["handle"] for o in turn["order"]] == ["alice"]
        assert turn["current"]["handle"] == "alice"
        assert turn["free"] is False
        assert turn["deadline"] is not None
        assert turn["remaining"] > 0

        expect(alice, "presence")
        announced = expect(alice, "turn")["turn"]
        assert announced["current"]["handle"] == "alice"

        register(handle="bob", display_name="Боб")
        with client.websocket_connect("/ws") as bob:
            hello_bob = expect(bob, "hello")
            assert [o["handle"] for o in hello_bob["turn"]["order"]] == [
                "alice",
                "bob",
            ]
            assert hello_bob["turn"]["current"]["handle"] == "alice"
            expect(bob, "presence")
            expect(bob, "turn")
            expect(alice, "presence")
            join_turn = expect(alice, "turn")["turn"]
            assert [o["handle"] for o in join_turn["order"]] == ["alice", "bob"]

            # Боб не в свою очередь — ошибка, сообщение не сохраняется.
            bob.send_json({"type": "say", "text": "рано"})
            error = expect(bob, "error")
            assert error["code"] == "not_your_turn"
            assert "Алиса" in error["message"]

            # Алиса говорит — ход переходит Бобу.
            alice.send_json({"type": "say", "text": "привет"})
            assert expect(alice, "message")["message"]["text"] == "привет"
            assert expect(bob, "message")["message"]["text"] == "привет"
            turn_event = expect(alice, "turn")["turn"]
            assert turn_event["current"]["handle"] == "bob"
            assert expect(bob, "turn")["turn"]["current"]["handle"] == "bob"

            # Нон-РП комментарий // разрешён вне очереди и ход не расходует.
            bob.send_json({"type": "say", "text": "// оос заметка"})
            comment = expect(alice, "message")["message"]
            assert comment["kind"] == "comment"
            assert comment["text"] == "оос заметка"
            assert expect(bob, "message")["message"]["kind"] == "comment"

            # Явное событие comment тоже разрешено и не меняет ход.
            alice.send_json({"type": "comment", "text": "ещё заметка"})
            assert expect(alice, "message")["message"]["kind"] == "comment"
            assert expect(bob, "message")["message"]["kind"] == "comment"

            # Ход всё ещё у Боба — его реплика проходит.
            bob.send_json({"type": "say", "text": "ответ"})
            assert expect(alice, "message")["message"]["text"] == "ответ"
            assert expect(bob, "message")["message"]["text"] == "ответ"
            assert expect(alice, "turn")["turn"]["current"]["handle"] == "alice"

    rows = db_rows(
        migrated,
        "SELECT kind, text FROM messages ORDER BY id",
    )
    assert rows == [
        ("say", "привет"),
        ("comment", "оос заметка"),
        ("comment", "ещё заметка"),
        ("say", "ответ"),
    ]


def test_emote_also_consumes_turn_and_comment_cannot_be_empty(
    register, client, migrated
):
    register(handle="alice", display_name="Алиса")
    with client.websocket_connect("/ws") as alice:
        expect(alice, "hello")
        register(handle="bob", display_name="Боб")
        with client.websocket_connect("/ws") as bob:
            expect(bob, "hello")
            for _ in range(2):
                expect(alice, "presence")
                expect(alice, "turn")
            bob.send_json({"type": "say", "text": "*машет*"})
            assert expect(bob, "error")["code"] == "not_your_turn"
            bob.send_json({"type": "say", "text": "//   "})
            assert expect(bob, "error")["code"] == "empty"
            alice.send_json({"type": "say", "text": "*машет рукой*"})
            msg = expect(alice, "message")["message"]
            assert msg["kind"] == "emote"
            assert msg["text"] == "машет рукой"
            assert expect(bob, "message")["message"]["kind"] == "emote"
            assert expect(alice, "turn")["turn"]["current"]["handle"] == "bob"
            bob.send_json({"type": "say", "text": "теперь можно"})
            assert expect(bob, "message")["message"]["text"] == "теперь можно"
            assert expect(alice, "message")["message"]["text"] == "теперь можно"

    rows = db_rows(migrated, "SELECT kind, text FROM messages ORDER BY id")
    assert rows == [("emote", "машет рукой"), ("say", "теперь можно")]


def test_turn_timeout_announces_free_turn(register, client):
    register(handle="alice", display_name="Алиса")
    with client.websocket_connect("/ws") as alice:
        expect(alice, "hello")
        expect(alice, "presence")
        expect(alice, "turn")
        # Ускоряем таймаут для теста — один участник, после таймаута свободный ход.
        client.app.state.turns.timeout = 0.08
        alice.send_json({"type": "say", "text": "раз"})
        expect(alice, "message")
        turn = expect(alice, "turn")["turn"]
        assert turn["free"] is False
        assert turn["current"]["handle"] == "alice"

        deadline_event = time.monotonic() + 3
        free_turn = None
        while time.monotonic() < deadline_event:
            event = alice.receive_json()
            if event["type"] == "turn" and event["turn"]["free"]:
                free_turn = event["turn"]
                break
        assert free_turn is not None
        assert free_turn["current"] is None
        assert free_turn["deadline"] is None
        assert free_turn["remaining"] is None

        # Из свободного хода можно говорить и очередь снова запускается.
        alice.send_json({"type": "say", "text": "после паузы"})
        assert expect(alice, "message")["message"]["text"] == "после паузы"
        resumed = expect(alice, "turn")["turn"]
        assert resumed["free"] is False
        assert resumed["current"]["handle"] == "alice"


def test_skip_event_only_current_and_full_circle_frees(register, client, migrated):
    register(handle="alice", display_name="Алиса")
    with client.websocket_connect("/ws") as alice:
        expect(alice, "hello")
        expect(alice, "presence")
        expect(alice, "turn")
        register(handle="bob", display_name="Боб")
        with client.websocket_connect("/ws") as bob:
            expect(bob, "hello")
            expect(bob, "presence")
            expect(bob, "turn")
            expect(alice, "presence")
            expect(alice, "turn")

            # Боб не может пропустить чужой ход.
            bob.send_json({"type": "skip"})
            error = expect(bob, "error")
            assert error["code"] == "not_your_turn"
            assert "Алиса" in error["message"]

            # Алиса пропускает свой ход — ход переходит Бобу.
            alice.send_json({"type": "skip"})
            assert expect(alice, "turn")["turn"]["current"]["handle"] == "bob"
            assert expect(bob, "turn")["turn"]["current"]["handle"] == "bob"

            # Боб пропускает — полный круг, свободный ход.
            bob.send_json({"type": "skip"})
            free_turn = expect(alice, "turn")["turn"]
            assert free_turn["free"] is True
            assert free_turn["current"] is None
            assert expect(bob, "turn")["turn"]["free"] is True

            # В свободный ход пропускать нечего.
            alice.send_json({"type": "skip"})
            assert expect(alice, "error")["code"] == "no_turn"

    rows = db_rows(migrated, "SELECT kind, text FROM messages ORDER BY id")
    assert rows == []


def test_move_appends_actor_to_end_of_new_location_queue(register, client, migrated):
    register(handle="alice", display_name="Алиса")
    with client.websocket_connect("/ws") as alice:
        hello = expect(alice, "hello")
        assert hello["location"]["slug"] == "square"
        expect(alice, "presence")
        expect(alice, "turn")

        register(handle="charlie", display_name="Чарли")
        move_to(migrated, "charlie", "tavern")
        with client.websocket_connect("/ws") as charlie:
            expect(charlie, "hello")
            expect(charlie, "presence")
            expect(charlie, "turn")

            alice.send_json({"type": "say", "text": "/go tavern"})
            moved = expect(alice, "moved")
            turn = moved["turn"]
            assert [o["handle"] for o in turn["order"]] == ["charlie", "alice"]
            assert turn["current"]["handle"] == "charlie"

            charlie_turn = expect(charlie, "turn")["turn"]
            assert [o["handle"] for o in charlie_turn["order"]] == [
                "charlie",
                "alice",
            ]
            assert charlie_turn["current"]["handle"] == "charlie"
            enter_charlie = expect(charlie, "message")["message"]
            assert enter_charlie["kind"] == "system"

            # Алиса после moved получает presence/turn новой комнаты и системку.
            expect(alice, "presence")
            alice_turn = expect(alice, "turn")["turn"]
            assert [o["handle"] for o in alice_turn["order"]] == ["charlie", "alice"]
            assert alice_turn["current"]["handle"] == "charlie"
            assert expect(alice, "message")["message"]["kind"] == "system"

            # Чарли ходит первым, затем Алиса (новая в конце очереди).
            charlie.send_json({"type": "say", "text": "добро пожаловать"})
            assert expect(alice, "message")["message"]["text"] == "добро пожаловать"
            assert expect(charlie, "message")["message"]["text"] == "добро пожаловать"
            assert expect(alice, "turn")["turn"]["current"]["handle"] == "alice"
            assert expect(charlie, "turn")["turn"]["current"]["handle"] == "alice"
            alice.send_json({"type": "say", "text": "спасибо"})
            assert expect(charlie, "message")["message"]["text"] == "спасибо"
            assert expect(charlie, "turn")["turn"]["current"]["handle"] == "charlie"


def test_disconnect_removes_noncurrent_player_from_order(register, client):
    register(handle="alice", display_name="Алиса")
    with client.websocket_connect("/ws") as alice:
        expect(alice, "hello")
        expect(alice, "presence")
        expect(alice, "turn")

        register(handle="bob", display_name="Боб")
        with client.websocket_connect("/ws") as bob:
            expect(bob, "hello")
            expect(bob, "presence")
            expect(bob, "turn")
            expect(alice, "presence")
            expect(alice, "turn")

            bob.close()

            presence = expect(alice, "presence")
            assert [o["handle"] for o in presence["occupants"]] == ["alice"]
            turn = expect(alice, "turn")["turn"]
            assert [o["handle"] for o in turn["order"]] == ["alice"]
            assert turn["current"]["handle"] == "alice"


def test_disconnect_current_player_passes_turn_to_online(register, client, migrated):
    register(handle="alice", display_name="Алиса")
    with client.websocket_connect("/ws") as alice:
        hello = expect(alice, "hello")
        assert hello["turn"]["current"]["handle"] == "alice"
        expect(alice, "presence")
        expect(alice, "turn")

        register(handle="bob", display_name="Боб")
        with client.websocket_connect("/ws") as bob:
            expect(bob, "hello")
            expect(bob, "presence")
            expect(bob, "turn")
            expect(alice, "presence")
            expect(alice, "turn")

            alice.close()

            presence = expect(bob, "presence")
            assert [o["handle"] for o in presence["occupants"]] == ["bob"]
            turn = expect(bob, "turn")["turn"]
            assert [o["handle"] for o in turn["order"]] == ["bob"]
            assert turn["current"]["handle"] == "bob"
            assert turn["free"] is False

            bob.send_json({"type": "say", "text": "теперь мой ход"})
            assert expect(bob, "message")["message"]["text"] == "теперь мой ход"
            assert expect(bob, "turn")["turn"]["current"]["handle"] == "bob"

    assert db_rows(migrated, 'SELECT location_slug, "order" FROM location_turns') == []


def test_disconnect_keeps_player_with_another_connection(register, client):
    register(handle="alice", display_name="Алиса")
    with ExitStack() as stack:
        first = stack.enter_context(client.websocket_connect("/ws"))
        expect(first, "hello")
        expect(first, "presence")
        expect(first, "turn")

        second = stack.enter_context(client.websocket_connect("/ws"))
        hello = expect(second, "hello")
        assert [o["handle"] for o in hello["turn"]["order"]] == ["alice"]
        expect(second, "presence")
        expect(second, "turn")
        expect(first, "presence")
        expect(first, "turn")

        second.close()
        presence = expect(first, "presence")
        assert [o["handle"] for o in presence["occupants"]] == ["alice"]

        first.send_json({"type": "say", "text": "я ещё здесь"})
        assert expect(first, "message")["message"]["text"] == "я ещё здесь"
        turn = expect(first, "turn")["turn"]
        assert [o["handle"] for o in turn["order"]] == ["alice"]
        assert turn["current"]["handle"] == "alice"
