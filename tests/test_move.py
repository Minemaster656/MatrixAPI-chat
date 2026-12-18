import sqlite3
import time


def db_rows(migrated, query: str, params: tuple = ()) -> list[tuple]:
    db = sqlite3.connect(migrated.data_dir / "matrixapi.db")
    try:
        return db.execute(query, params).fetchall()
    finally:
        db.close()


def db_exec(migrated, query: str, params: tuple = ()) -> None:
    db = sqlite3.connect(migrated.data_dir / "matrixapi.db")
    try:
        db.execute(query, params)
        db.commit()
    finally:
        db.close()


def move_to(migrated, handle: str, slug: str) -> None:
    db_exec(
        migrated,
        "UPDATE accounts SET current_location_id = (SELECT id FROM locations WHERE slug = ?)"
        " WHERE handle = ?",
        (slug, handle),
    )


def location_of(migrated, handle: str) -> str | None:
    rows = db_rows(
        migrated,
        "SELECT l.slug FROM accounts a JOIN locations l ON l.id = a.current_location_id"
        " WHERE a.handle = ?",
        (handle,),
    )
    return rows[0][0] if rows else None


def expect(ws, event_type: str) -> dict:
    while True:
        event = ws.receive_json()
        if event["type"] == event_type:
            return event


def barrier(ws) -> None:
    ws.send_json({"type": "ping"})
    while True:
        event = ws.receive_json()
        if event == {"type": "pong"}:
            return
        assert event["type"] in {"turn", "presence", "message"}, (
            f"Неожиданное событие перед pong: {event!r}"
        )


# --- переход и уведомления ---


def test_go_moves_actor_and_notifies_both_rooms(register, client, migrated):
    register(handle="alice", display_name="Алиса")
    with client.websocket_connect("/ws") as alice:
        expect(alice, "hello")
        expect(alice, "presence")

        register(handle="bob", display_name="Боб")
        with client.websocket_connect("/ws") as bob:
            expect(bob, "hello")
            joined = expect(bob, "presence")
            assert sorted(o["handle"] for o in joined["occupants"]) == ["alice", "bob"]

            register(handle="charlie", display_name="Чарли")
            move_to(migrated, "charlie", "tavern")
            with client.websocket_connect("/ws") as charlie:
                hello_charlie = expect(charlie, "hello")
                assert hello_charlie["location"]["slug"] == "tavern"
                only_charlie = expect(charlie, "presence")
                assert [o["handle"] for o in only_charlie["occupants"]] == ["charlie"]

                # Алиса в площади шлёт команду перехода
                alice.send_json({"type": "say", "text": "/go tavern"})

                moved = expect(alice, "moved")
                assert moved["location"]["slug"] == "tavern"
                assert sorted(o["handle"] for o in moved["occupants"]) == [
                    "alice",
                    "charlie",
                ]
                assert [exit_["slug"] for exit_ in moved["exits"]] == ["square"]

                new_presence = expect(alice, "presence")
                assert new_presence["location_id"] == moved["location"]["id"]
                enter_for_alice = expect(alice, "message")["message"]
                assert enter_for_alice["kind"] == "system"
                assert enter_for_alice["text"] == "Алиса входит в локацию"
                barrier(alice)

                # Боб в площади: Алиса ушла, пришла системная плашка
                bob_presence = expect(bob, "presence")
                assert [o["handle"] for o in bob_presence["occupants"]] == ["bob"]
                leave_for_bob = expect(bob, "message")["message"]
                assert leave_for_bob["kind"] == "system"
                assert leave_for_bob["text"] == "Алиса покидает локацию"
                barrier(bob)

                # Чарли в таверне: Алиса вошла
                charlie_presence = expect(charlie, "presence")
                assert sorted(o["handle"] for o in charlie_presence["occupants"]) == [
                    "alice",
                    "charlie",
                ]
                enter_for_charlie = expect(charlie, "message")["message"]
                assert enter_for_charlie["text"] == "Алиса входит в локацию"
                barrier(charlie)

                assert location_of(migrated, "alice") == "tavern"

                # После перехода ход у Чарли (он был в таверне раньше),
                # затем у Алисы. Оба видят сообщения друг друга, Боб — нет.
                charlie.send_json({"type": "say", "text": "привет из таверны"})
                seen = expect(charlie, "message")["message"]
                assert seen["text"] == "привет из таверны"
                assert seen["author"]["handle"] == "charlie"
                seen = expect(alice, "message")["message"]
                assert seen["text"] == "привет из таверны"
                assert seen["author"]["handle"] == "charlie"

                alice.send_json({"type": "say", "text": "ответ из таверны"})
                seen = expect(charlie, "message")["message"]
                assert seen["text"] == "ответ из таверны"
                assert seen["author"]["handle"] == "alice"
                assert expect(alice, "message")["message"]["text"] == "ответ из таверны"

                time.sleep(0.05)
                barrier(bob)

                bob.send_json({"type": "say", "text": "привет из площади"})
                seen = expect(bob, "message")["message"]
                assert seen["text"] == "привет из площади"

                time.sleep(0.05)
                barrier(alice)
                barrier(charlie)

    rows = db_rows(
        migrated,
        "SELECT l.slug, m.kind, m.text FROM messages m"
        " JOIN locations l ON l.id = m.location_id ORDER BY m.id",
    )
    assert rows == [
        ("square", "system", "Алиса покидает локацию"),
        ("tavern", "system", "Алиса входит в локацию"),
        ("tavern", "say", "привет из таверны"),
        ("tavern", "say", "ответ из таверны"),
        ("square", "say", "привет из площади"),
    ]


# --- справка и список выходов ---


def test_help_and_exits_notice(register, client, migrated):
    register(handle="alice", display_name="Алиса")
    with client.websocket_connect("/ws") as ws:
        expect(ws, "hello")
        expect(ws, "presence")

        ws.send_json({"type": "say", "text": "/help"})
        help_notice = expect(ws, "notice")
        assert "/go" in help_notice["text"]

        ws.send_json({"type": "say", "text": "/go"})
        exits_notice = expect(ws, "notice")
        assert "tavern" in exits_notice["text"]
        assert "Таверна" in exits_notice["text"]

        ws.send_json({"type": "say", "text": "/dance"})
        unknown_notice = expect(ws, "notice")
        assert "Неизвестная команда" in unknown_notice["text"]

        # Служебные ответы не попадают в чат и не меняют состояние
        barrier(ws)

    assert location_of(migrated, "alice") == "square"
    assert db_rows(migrated, "SELECT COUNT(*) FROM messages") == [(0,)]


# --- ошибки и граничные случаи ---


def test_go_errors_and_case(register, client, migrated):
    register(handle="alice", display_name="Алиса")
    with client.websocket_connect("/ws") as ws:
        expect(ws, "hello")
        expect(ws, "presence")

        ws.send_json({"type": "say", "text": "/go nowhere"})
        assert expect(ws, "error")["code"] == "no_exit"

        # Локация есть, но ребра из площади туда нет
        db_exec(
            migrated,
            "INSERT INTO locations (slug, name, icon, gradient_from, gradient_to,"
            " accent_color, text_color, created_at)"
            " VALUES ('attic', 'Чердак', '', '#111111', '#222222', '#533483',"
            " '#ffffff', CURRENT_TIMESTAMP)",
        )
        ws.send_json({"type": "say", "text": "/go attic"})
        assert expect(ws, "error")["code"] == "no_exit"

        ws.send_json({"type": "say", "text": "/go square"})
        assert expect(ws, "error")["code"] == "already_there"

        ws.send_json({"type": "say", "text": "/go tavern лишнее"})
        notice = expect(ws, "notice")
        assert "Формат" in notice["text"]

        # Слаг регистронезависим
        ws.send_json({"type": "say", "text": "/go TAVERN"})
        moved = expect(ws, "moved")
        assert moved["location"]["slug"] == "tavern"
        assert location_of(migrated, "alice") == "tavern"
        # Разгребаем presence + системное сообщение о входе
        expect(ws, "message")
        barrier(ws)

        # Явный emote с текстом команды — это эмоут, а не команда
        ws.send_json({"type": "emote", "text": "/go square"})
        message = expect(ws, "message")["message"]
        assert message["kind"] == "emote"
        assert message["text"] == "/go square"
        assert location_of(migrated, "alice") == "tavern"

        # Envelope action: неизвестное/битое
        ws.send_json({"type": "action", "action": "fly"})
        assert expect(ws, "error")["code"] == "unknown_action"
        ws.send_json({"type": "action", "action": 42})
        assert expect(ws, "error")["code"] == "bad_action"
        ws.send_json({"type": "action", "action": "move"})
        assert expect(ws, "error")["code"] == "no_target"

        # Envelope action: рабочий переход обратно
        ws.send_json({"type": "action", "action": "move", "target": "square"})
        moved = expect(ws, "moved")
        assert moved["location"]["slug"] == "square"
        assert location_of(migrated, "alice") == "square"
        expect(ws, "message")
        barrier(ws)

    kinds = db_rows(migrated, "SELECT kind, text FROM messages ORDER BY id")
    assert ("emote", "/go square") in kinds
    assert all(not text.startswith("/go tavern") for _, text in kinds)
