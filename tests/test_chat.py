import sqlite3
import time

import pytest
from starlette.websockets import WebSocketDisconnect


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
        "UPDATE accounts SET current_location_slug = ? WHERE handle = ?",
        (slug, handle),
    )


def expect(ws, event_type: str) -> dict:
    """Читает события, пропуская прочие, пока не придёт нужное."""
    while True:
        event = ws.receive_json()
        if event["type"] == event_type:
            return event


def barrier(ws) -> None:
    """Ping/pong-барьер: дожидаемся pong, пропуская фоновые события (turn)."""
    ws.send_json({"type": "ping"})
    while True:
        event = ws.receive_json()
        if event == {"type": "pong"}:
            return
        assert event["type"] in {"turn", "presence", "message"}, (
            f"Неожиданное событие перед pong: {event!r}"
        )


# --- страница /play ---


def test_play_requires_login(client):
    response = client.get("/play", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_play_page_renders(register, client):
    register(display_name="Алиса", handle="alice")
    response = client.get("/play")
    assert response.status_code == 200
    assert "Площадь" in response.text
    assert "js/chat.js" in response.text
    assert "vendor/markdown-it.min.js" in response.text
    assert "vendor/purify.min.js" in response.text


# --- подключение ---


def test_ws_requires_auth(client):
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("/ws"):
            pass
    assert exc_info.value.code == 4401


def test_ws_rejects_foreign_origin(register, client):
    register()
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("/ws", headers={"origin": "http://evil.example"}):
            pass
    assert exc_info.value.code == 4403


def test_ws_allows_same_origin(register, client):
    register()
    with client.websocket_connect("/ws", headers={"origin": "http://testserver"}) as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello"


def test_ws_allows_same_host_with_explicit_port(register, client):
    """Прокси может передать Host без порта, а браузер — Origin с портом."""
    register()
    with client.websocket_connect(
        "/ws", headers={"origin": "http://testserver:8080"}
    ) as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello"


def test_hello_presence_and_say(register, client, migrated):
    register(handle="alice", display_name="Алиса")
    with client.websocket_connect("/ws") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello"
        assert hello["self"]["handle"] == "alice"
        assert hello["self"]["kind"] == "human"
        assert hello["location"]["slug"] == "square"
        assert [exit_["slug"] for exit_ in hello["exits"]] == ["tavern"]
        assert [occupant["handle"] for occupant in hello["occupants"]] == ["alice"]

        presence = ws.receive_json()
        assert presence["type"] == "presence"
        assert [occupant["handle"] for occupant in presence["occupants"]] == ["alice"]

        ws.send_json({"type": "say", "text": "привет *осматривается*"})
        event = expect(ws, "message")
        message = event["message"]
        assert message["kind"] == "say"
        assert message["text"] == "привет *осматривается*"
        assert message["author"]["handle"] == "alice"
        assert message["location"] == hello["location"]["slug"]

        barrier(ws)

    rows = db_rows(
        migrated,
        "SELECT kind, text, author_id FROM messages ORDER BY id",
    )
    assert len(rows) == 1
    assert rows[0][0] == "say"
    assert rows[0][1] == "привет *осматривается*"
    assert rows[0][2] is not None


def test_emote_detection(register, client):
    register()
    with client.websocket_connect("/ws") as ws:
        expect(ws, "hello")

        ws.send_json({"type": "say", "text": "*осматривается*"})
        message = expect(ws, "message")["message"]
        assert (message["kind"], message["text"]) == ("emote", "осматривается")

        ws.send_json({"type": "emote", "text": "машет рукой"})
        message = expect(ws, "message")["message"]
        assert (message["kind"], message["text"]) == ("emote", "машет рукой")

        ws.send_json({"type": "say", "text": "**не эмоут**"})
        message = expect(ws, "message")["message"]
        assert (message["kind"], message["text"]) == ("say", "**не эмоут**")

        ws.send_json({"type": "say", "text": "  *  *  "})
        message = expect(ws, "message")["message"]
        assert message["kind"] == "say"


def test_validation_and_errors(register, client):
    register()
    with client.websocket_connect("/ws") as ws:
        expect(ws, "hello")

        ws.send_json({"type": "say", "text": "   "})
        assert expect(ws, "error")["code"] == "empty"

        ws.send_json({"type": "say", "text": "x" * 2001})
        assert expect(ws, "error")["code"] == "too_long"

        ws.send_json({"type": "say", "text": 123})
        assert expect(ws, "error")["code"] == "bad_message"

        ws.send_text("not json at all")
        assert expect(ws, "error")["code"] == "bad_json"

        ws.send_json({"type": "unknown"})
        assert expect(ws, "error")["code"] == "unknown_event"

        ws.send_json({"type": "action", "action": "move"})
        assert expect(ws, "error")["code"] == "no_target"

        ws.send_json({"type": "action", "action": "teleport"})
        assert expect(ws, "error")["code"] == "unknown_action"

        ws.send_json({"type": "action", "action": 42})
        assert expect(ws, "error")["code"] == "bad_action"

        barrier(ws)


# --- изоляция локаций ---


def test_messages_isolated_between_locations(register, client, migrated):
    register(handle="alice", display_name="Алиса")

    with client.websocket_connect("/ws") as alice:
        expect(alice, "hello")
        expect(alice, "presence")

        register(handle="bob", display_name="Боб")
        move_to(migrated, "bob", "tavern")

        with client.websocket_connect("/ws") as bob:
            hello = bob.receive_json()
            assert hello["location"]["slug"] == "tavern"
            assert [exit_["slug"] for exit_ in hello["exits"]] == ["square"]

            # Боб пишет в таверне — Алиса в площади не должна это получить
            bob.send_json({"type": "say", "text": "привет из таверны"})
            message = expect(bob, "message")["message"]
            assert message["text"] == "привет из таверны"

            time.sleep(0.05)
            barrier(alice)

            # Алиса пишет в площади — Боб в таверне не должен это получить
            alice.send_json({"type": "say", "text": "привет из площади"})
            message = expect(alice, "message")["message"]
            assert message["text"] == "привет из площади"

            time.sleep(0.05)
            barrier(bob)

    square_messages = db_rows(
        migrated,
        "SELECT text FROM messages WHERE location_slug = 'square'",
    )
    tavern_messages = db_rows(
        migrated,
        "SELECT text FROM messages WHERE location_slug = 'tavern'",
    )
    assert square_messages == [("привет из площади",)]
    assert tavern_messages == [("привет из таверны",)]


# --- presence ---


def test_presence_on_connect_and_disconnect(register, client):
    register(handle="alice", display_name="Алиса")
    with client.websocket_connect("/ws") as alice:
        expect(alice, "hello")
        first = expect(alice, "presence")
        assert [o["handle"] for o in first["occupants"]] == ["alice"]

        register(handle="bob", display_name="Боб")
        with client.websocket_connect("/ws") as bob:
            expect(bob, "hello")
            joined = expect(alice, "presence")
            assert sorted(o["handle"] for o in joined["occupants"]) == ["alice", "bob"]

        left = expect(alice, "presence")
        assert [o["handle"] for o in left["occupants"]] == ["alice"]


# --- история ---


def test_history_pagination(register, client, migrated):
    register()
    with client.websocket_connect("/ws") as ws:
        expect(ws, "hello")
        for index in range(1, 4):
            ws.send_json({"type": "say", "text": f"сообщение {index}"})
            expect(ws, "message")

    response = client.get("/api/locations/square/messages?limit=2")
    assert response.status_code == 200
    data = response.json()
    assert [m["text"] for m in data["messages"]] == ["сообщение 2", "сообщение 3"]
    assert data["has_more"] is True
    first_id = data["messages"][0]["id"]

    older = client.get(f"/api/locations/square/messages?limit=2&before={first_id}")
    assert older.status_code == 200
    older_data = older.json()
    assert [m["text"] for m in older_data["messages"]] == ["сообщение 1"]
    assert older_data["has_more"] is False

    assert client.get("/api/locations/unknown/messages").status_code == 404
    assert client.get("/api/locations/square/messages?limit=0").status_code == 422
    assert client.get("/api/locations/square/messages?limit=101").status_code == 422

    # без сессии — 401
    client.cookies.clear()
    assert client.get("/api/locations/square/messages").status_code == 401
