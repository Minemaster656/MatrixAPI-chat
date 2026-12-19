import hashlib
import re
import sqlite3

import pytest
from starlette.websockets import WebSocketDisconnect

TOKEN_RE = re.compile(r'<pre class="token-box">\s*(mtx_[A-Za-z0-9_-]+)\s*</pre>')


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


def bot_id(migrated, handle: str) -> int:
    return db_rows(
        migrated, "SELECT id FROM accounts WHERE kind = 'bot' AND handle = ?", (handle,)
    )[0][0]


def extract_token(response) -> str:
    match = TOKEN_RE.search(response.text)
    assert match, "токен бота не найден в ответе"
    return match.group(1)


def create_bot(
    client,
    csrf,
    handle: str = "botty",
    display_name: str = "Ботти",
    accent_color: str = "#33aa55",
    token: str | None = None,
):
    page = client.get("/bots")
    form_token = token if token is not None else csrf(page.text)
    return client.post(
        "/bots",
        data={
            "handle": handle,
            "display_name": display_name,
            "accent_color": accent_color,
            "csrf_token": form_token,
        },
        follow_redirects=False,
    )


def expect(ws, event_type: str) -> dict:
    while True:
        event = ws.receive_json()
        if event["type"] == event_type:
            return event


# --- страница /bots ---


def test_bots_requires_login(client):
    response = client.get("/bots", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_bots_page_empty(register, client):
    register()
    response = client.get("/bots")
    assert response.status_code == 200
    assert "Новый бот" in response.text
    assert "Ботов пока нет" in response.text
    assert "/bots" in response.text


def test_create_bot_shows_token_once(register, client, csrf, migrated):
    register(handle="gleb", display_name="Глеб")

    response = create_bot(client, csrf)
    assert response.status_code == 200
    token = extract_token(response)
    assert token.startswith("mtx_")
    assert "Ботти" in response.text

    row = db_rows(
        migrated,
        "SELECT kind, password_hash, developer_id, token_hash, current_location_slug,"
        " accent_color FROM accounts WHERE handle = 'botty'",
    )[0]
    kind, password_hash, developer_id, token_hash, location_slug, accent_color = row
    assert kind == "bot"
    assert password_hash is None
    assert developer_id is not None
    assert token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert token_hash != token
    assert accent_color == "#33aa55"
    assert location_slug == "square"

    # Токен больше не показывается — ни на странице, ни в списке.
    again = client.get("/bots")
    assert token not in again.text
    assert "Ботти" in again.text
    assert "@botty" in again.text


def test_bot_profile_shows_developer_and_login_denied(register, client, csrf):
    register(handle="gleb", display_name="Глеб")
    token = extract_token(create_bot(client, csrf))

    profile = client.get("/profile/botty")
    assert profile.status_code == 200
    assert "бот" in profile.text
    assert "Разработчик" in profile.text
    assert "/profile/gleb" in profile.text

    login_page = client.get("/login")
    match = re.search(r'name="csrf_token" value="([^"]+)"', login_page.text)
    assert match
    response = client.post(
        "/login",
        data={
            "handle": "botty",
            "password": token,
            "next": "/play",
            "csrf_token": match.group(1),
        },
        follow_redirects=False,
    )
    assert response.status_code == 401


@pytest.mark.parametrize(
    ("handle", "display_name", "accent_color", "needle"),
    [
        ("ab", "Бот", "#33aa55", "Логин"),
        ("gleb", "Дубликат", "#33aa55", "занят"),
        ("botty", "", "#33aa55", "Имя"),
        ("botty", "Бот", "green", "Акцентный цвет"),
    ],
)
def test_create_bot_validation(
    register, client, csrf, handle, display_name, accent_color, needle
):
    register(handle="gleb", display_name="Глеб")
    response = create_bot(
        client,
        csrf,
        handle=handle,
        display_name=display_name,
        accent_color=accent_color,
    )
    assert response.status_code == 400
    assert needle in response.text
    assert TOKEN_RE.search(response.text) is None


def test_create_bot_duplicate_bot_handle(register, client, csrf):
    register()
    create_bot(client, csrf)
    response = create_bot(client, csrf, display_name="Второй")
    assert response.status_code == 400
    assert "занят" in response.text


def test_bots_csrf_required(register, client):
    register()
    response = create_bot(client, None, token="")
    assert response.status_code == 403


def test_regenerate_token(register, client, csrf, migrated):
    register()
    first = extract_token(create_bot(client, csrf))
    account_id = bot_id(migrated, "botty")

    page = client.get("/bots")
    response = client.post(
        f"/bots/{account_id}/token",
        data={"csrf_token": csrf(page.text)},
    )
    assert response.status_code == 200
    second = extract_token(response)
    assert second != first
    stored = db_rows(
        migrated, "SELECT token_hash FROM accounts WHERE id = ?", (account_id,)
    )[0][0]
    assert stored == hashlib.sha256(second.encode()).hexdigest()

    with client.websocket_connect(
        "/ws/bot", headers={"authorization": f"Bearer {first}"}
    ) as ws:
        with pytest.raises(WebSocketDisconnect) as exc_info:
            ws.receive_json()
        assert exc_info.value.code == 4401

    with client.websocket_connect(
        "/ws/bot", headers={"authorization": f"Bearer {second}"}
    ) as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello"
        assert hello["self"]["handle"] == "botty"


def test_bot_ownership(register, client, csrf, migrated):
    register(handle="alice", display_name="Алиса")
    create_bot(client, csrf, handle="helper")
    account_id = bot_id(migrated, "helper")

    register(handle="bob", display_name="Боб")
    page = client.get("/bots")
    assert "helper" not in page.text
    token = csrf(page.text)

    response = client.post(f"/bots/{account_id}/token", data={"csrf_token": token})
    assert response.status_code == 404
    response = client.post(f"/bots/{account_id}/delete", data={"csrf_token": token})
    assert response.status_code == 404
    assert db_rows(migrated, "SELECT id FROM accounts WHERE id = ?", (account_id,))

    # Нельзя перевыпустить токен человеку.
    human_id = db_rows(migrated, "SELECT id FROM accounts WHERE handle = 'alice'")[0][0]
    response = client.post(f"/bots/{human_id}/token", data={"csrf_token": token})
    assert response.status_code == 404


def test_delete_bot_removes_row_and_avatar(register, client, csrf, migrated, settings):
    register()
    extract_token(create_bot(client, csrf))
    account_id = bot_id(migrated, "botty")

    avatar = settings.avatars_dir / "bot.webp"
    settings.ensure_dirs()
    avatar.write_bytes(b"fake")
    db_exec(
        migrated,
        "UPDATE accounts SET avatar_path = 'bot.webp' WHERE id = ?",
        (account_id,),
    )

    page = client.get("/bots")
    response = client.post(
        f"/bots/{account_id}/delete",
        data={"csrf_token": csrf(page.text)},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/bots"
    assert (
        db_rows(migrated, "SELECT id FROM accounts WHERE id = ?", (account_id,)) == []
    )
    assert not avatar.exists()
    assert "botty" not in client.get("/bots").text


# --- WebSocket /ws/bot ---


@pytest.mark.parametrize(
    ("headers", "url"),
    [
        ({}, "/ws/bot"),
        ({"authorization": "Bearer mtx_notarealtoken"}, "/ws/bot"),
        ({"authorization": "Basic abc"}, "/ws/bot"),
        ({}, "/ws/bot?token=nope"),
    ],
)
def test_ws_bot_rejects_bad_token(register, client, headers, url):
    register()
    with client.websocket_connect(url, headers=headers) as ws:
        with pytest.raises(WebSocketDisconnect) as exc_info:
            ws.receive_json()
        assert exc_info.value.code == 4401


def test_ws_bot_hello_say_emote_and_move(register, client, csrf, migrated):
    register()
    token = extract_token(
        create_bot(client, csrf, handle="botty", display_name="Ботти")
    )

    with client.websocket_connect(
        "/ws/bot", headers={"authorization": f"Bearer {token}"}
    ) as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello"
        assert hello["self"]["kind"] == "bot"
        assert hello["self"]["handle"] == "botty"
        assert hello["location"]["slug"] == "square"
        assert any(o["handle"] == "botty" for o in hello["occupants"])
        assert any(exit_["slug"] == "tavern" for exit_ in hello["exits"])

        ws.send_json({"type": "say", "text": "привет. *осматривается*"})
        message = expect(ws, "message")
        assert message["message"]["kind"] == "say"
        assert message["message"]["text"] == "привет. *осматривается*"
        assert message["message"]["author"]["kind"] == "bot"
        assert message["message"]["author"]["handle"] == "botty"

        ws.send_json({"type": "say", "text": "*машет рукой*"})
        message = expect(ws, "message")
        assert message["message"]["kind"] == "emote"
        assert message["message"]["text"] == "машет рукой"

        ws.send_json({"type": "action", "action": "move", "target": "tavern"})
        moved = expect(ws, "moved")
        assert moved["location"]["slug"] == "tavern"
        slug = db_rows(
            migrated,
            "SELECT current_location_slug FROM accounts WHERE handle = 'botty'",
        )[0][0]
        assert slug == "tavern"

        # Команда /go у бота работает так же, как у человека.
        ws.send_json({"type": "say", "text": "/go square"})
        moved = expect(ws, "moved")
        assert moved["location"]["slug"] == "square"

        ws.send_json({"type": "action", "action": "move", "target": "nowhere"})
        error = expect(ws, "error")
        assert error["code"] == "no_exit"

        ws.send_json({"type": "say", "text": "   "})
        error = expect(ws, "error")
        assert error["code"] == "empty"

    rows = db_rows(
        migrated,
        "SELECT kind, text FROM messages WHERE author_id = (SELECT id FROM accounts"
        " WHERE handle = 'botty') ORDER BY id",
    )
    assert ("say", "привет. *осматривается*") in rows
    assert ("emote", "машет рукой") in rows
    # Команды в историю не пишутся.
    assert all("/go" not in text for _, text in rows)


def test_ws_bot_profile_lookup(register, client, csrf):
    register(handle="alice", display_name="Алиса")
    token = extract_token(create_bot(client, csrf))

    with client.websocket_connect(
        "/ws/bot", headers={"authorization": f"Bearer {token}"}
    ) as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello"

        ws.send_json({"type": "profile", "id": 1, "handle": "alice"})
        resp = expect(ws, "profile")
        assert resp["id"] == 1
        assert resp["account"]["handle"] == "alice"
        assert resp["account"]["display_name"] == "Алиса"
        assert resp["account"]["kind"] == "human"

        ws.send_json({"type": "profile", "id": 2, "handle": "несуществующий"})
        resp = expect(ws, "profile")
        assert resp["id"] == 2
        assert resp["account"] is None

        ws.send_json({"type": "profile", "id": 3, "account_id": hello["self"]["id"]})
        resp = expect(ws, "profile")
        assert resp["id"] == 3
        assert resp["account"]["handle"] == hello["self"]["handle"]


def test_ws_bot_query_token_and_human_presence(register, client, csrf):
    register(handle="alice", display_name="Алиса")
    token = extract_token(create_bot(client, csrf))

    with client.websocket_connect("/ws") as human_ws:
        hello = human_ws.receive_json()
        assert hello["type"] == "hello"
        assert hello["location"]["slug"] == "square"
        own_presence = expect(human_ws, "presence")
        assert {o["handle"] for o in own_presence["occupants"]} == {"alice"}

        with client.websocket_connect(f"/ws/bot?token={token}") as bot_ws:
            bot_hello = bot_ws.receive_json()
            assert bot_hello["type"] == "hello"
            assert bot_hello["self"]["kind"] == "bot"

            presence = expect(human_ws, "presence")
            handles = {o["handle"] for o in presence["occupants"]}
            assert {"alice", "botty"} <= handles

            # Первым ходит Алиса (она была в локации раньше бота).
            human_ws.send_json({"type": "say", "text": "привет боту"})
            first = expect(human_ws, "message")
            assert first["message"]["author"]["handle"] == "alice"

            bot_ws.send_json({"type": "say", "text": "на связи"})
            message = expect(human_ws, "message")
            assert message["message"]["text"] == "на связи"
            assert message["message"]["author"]["handle"] == "botty"
        presence = expect(human_ws, "presence")
        handles = {o["handle"] for o in presence["occupants"]}
        assert "alice" in handles
        assert "botty" not in handles
