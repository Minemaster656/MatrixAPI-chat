import io
import sqlite3

import pytest
from PIL import Image


def make_png(
    width: int = 800, height: int = 600, color: tuple[int, int, int] = (200, 30, 40)
) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, format="PNG")
    return buffer.getvalue()


def db_rows(migrated, query: str, params: tuple = ()) -> list[tuple]:
    db = sqlite3.connect(migrated.data_dir / "matrixapi.db")
    try:
        return db.execute(query, params).fetchall()
    finally:
        db.close()


def db_exec(migrated, query: str, params: tuple = ()) -> None:
    db = sqlite3.connect(migrated.data_dir / "matrixapi.db")
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute(query, params)
        db.commit()
    finally:
        db.close()


# --- регистрация ---


def test_register_creates_human_in_spawn_location(register, migrated):
    response = register(handle="gleb", display_name="Глеб")
    assert response.status_code == 303
    assert response.headers["location"] == "/settings"

    rows = db_rows(
        migrated,
        "SELECT kind, handle, display_name, password_hash, current_location_id, token_hash, developer_id"
        " FROM accounts WHERE handle = 'gleb'",
    )
    assert len(rows) == 1
    kind, handle, display_name, password_hash, location_id, token_hash, developer_id = (
        rows[0]
    )
    assert (kind, handle, display_name) == ("human", "gleb", "Глеб")
    assert password_hash.startswith("$argon2")
    spawn_id = db_rows(migrated, "SELECT id FROM locations WHERE slug = 'square'")[0][0]
    assert location_id == spawn_id
    assert token_hash is None and developer_id is None


def test_register_normalizes_handle_and_rejects_case_duplicate(
    register, client, csrf, migrated
):
    assert register(handle="  Gleb_One ", display_name="Глеб").status_code == 303
    handles = [row[0] for row in db_rows(migrated, "SELECT handle FROM accounts")]
    assert handles == ["gleb_one"]

    page = client.get("/register")
    response = client.post(
        "/register",
        data={
            "handle": "GLEB_ONE",
            "display_name": "Другой",
            "password": "password123",
            "password_repeat": "password123",
            "csrf_token": csrf(page.text),
        },
    )
    assert response.status_code == 400
    assert "уже занят" in response.text


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("handle", "ab", "Логин"),
        ("handle", "плохой логин", "Логин"),
        ("display_name", "   ", "Имя персонажа"),
        ("password", "short", "минимум"),
    ],
)
def test_register_validation(client, csrf, field, value, expected):
    page = client.get("/register")
    data = {
        "handle": "valid_handle",
        "display_name": "Имя",
        "password": "password123",
        "password_repeat": "password123",
        "csrf_token": csrf(page.text),
    }
    data[field] = value
    if field == "password":
        data["password_repeat"] = value
    response = client.post("/register", data=data)
    assert response.status_code == 400
    assert expected in response.text


def test_register_passwords_mismatch(client, csrf):
    page = client.get("/register")
    response = client.post(
        "/register",
        data={
            "handle": "mismatch",
            "display_name": "Имя",
            "password": "password123",
            "password_repeat": "password124",
            "csrf_token": csrf(page.text),
        },
    )
    assert response.status_code == 400
    assert "не совпадают" in response.text


def test_register_requires_csrf(client):
    response = client.post(
        "/register",
        data={
            "handle": "nocsrf",
            "display_name": "Имя",
            "password": "password123",
            "password_repeat": "password123",
        },
    )
    assert response.status_code == 403


# --- вход / выход ---


def test_login_and_logout(client, register, csrf):
    register()
    assert client.get("/").text.count("Выйти") == 1

    settings_page = client.get("/settings")
    assert settings_page.status_code == 200
    logout = client.post(
        "/logout", data={"csrf_token": csrf(settings_page.text)}, follow_redirects=False
    )
    assert logout.status_code == 303
    assert logout.headers["location"] == "/"
    assert client.get("/settings", follow_redirects=False).status_code == 303

    page = client.get("/login")
    wrong = client.post(
        "/login",
        data={"handle": "gleb", "password": "wrong", "csrf_token": csrf(page.text)},
    )
    assert wrong.status_code == 401
    assert "Неверный логин или пароль" in wrong.text

    ok = client.post(
        "/login",
        data={
            "handle": "GLEB",
            "password": "password123",
            "csrf_token": csrf(wrong.text),
        },
        follow_redirects=False,
    )
    assert ok.status_code == 303
    assert ok.headers["location"] == "/play"


def test_login_next_only_local(client, register, csrf):
    register()
    page = client.get("/login")
    token = csrf(page.text)

    evil = client.post(
        "/login",
        data={
            "handle": "gleb",
            "password": "password123",
            "next": "//evil.example",
            "csrf_token": token,
        },
        follow_redirects=False,
    )
    assert evil.status_code == 303
    assert evil.headers["location"] == "/play"

    fresh = csrf(client.get("/login").text)
    local = client.post(
        "/login",
        data={
            "handle": "gleb",
            "password": "password123",
            "next": "/settings",
            "csrf_token": fresh,
        },
        follow_redirects=False,
    )
    assert local.status_code == 303
    assert local.headers["location"] == "/settings"


def test_anonymous_settings_redirects_to_login(client):
    response = client.get("/settings", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


# --- профиль ---


def test_profile_page(register, client):
    register(handle="gleb", display_name="Глеб")
    response = client.get("/profile/gleb")
    assert response.status_code == 200
    assert "Глеб" in response.text
    assert "@gleb" in response.text
    assert "Площадь" in response.text
    assert 'href="/settings"' in response.text

    assert client.get("/profile/missing").status_code == 404


def test_bot_profile_shows_developer(register, client, migrated):
    register(handle="developer", display_name="Разраб")
    developer_id = db_rows(
        migrated, "SELECT id FROM accounts WHERE handle = 'developer'"
    )[0][0]
    db_exec(
        migrated,
        "INSERT INTO accounts (kind, handle, display_name, bio, accent_color, developer_id, token_hash)"
        " VALUES ('bot', 'keeper', 'Смотритель', 'Следит за порядком', '#123456', ?, 'tokenhash')",
        (developer_id,),
    )

    response = client.get("/profile/keeper")
    assert response.status_code == 200
    assert "Смотритель" in response.text
    assert "бот" in response.text
    assert "Разработчик" in response.text
    assert 'href="/profile/developer"' in response.text
    assert "Следит за порядком" in response.text


# --- настройки профиля ---


def test_settings_profile_update(register, client, csrf, migrated):
    register()
    page = client.get("/settings")
    response = client.post(
        "/settings/profile",
        data={
            "display_name": "Новое имя",
            "bio": "Люблю таверну",
            "accent_color": "#12AB34",
            "csrf_token": csrf(page.text),
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/settings?saved=profile"

    row = db_rows(
        migrated,
        "SELECT display_name, bio, accent_color FROM accounts WHERE handle = 'gleb'",
    )[0]
    assert row == ("Новое имя", "Люблю таверну", "#12ab34")
    assert "Профиль сохранён" in client.get("/settings?saved=profile").text


def test_settings_profile_rejects_bad_color(register, client, csrf):
    register()
    page = client.get("/settings")
    response = client.post(
        "/settings/profile",
        data={
            "display_name": "Имя",
            "bio": "",
            "accent_color": "red",
            "csrf_token": csrf(page.text),
        },
    )
    assert response.status_code == 400
    assert "#rrggbb" in response.text


# --- аватары ---


def test_avatar_upload_and_replace(register, client, csrf, migrated):
    register()
    page = client.get("/settings")
    response = client.post(
        "/settings/profile",
        data={
            "display_name": "Глеб",
            "bio": "",
            "accent_color": "#533483",
            "csrf_token": csrf(page.text),
        },
        files={"avatar": ("photo.png", make_png(), "image/png")},
        follow_redirects=False,
    )
    assert response.status_code == 303

    first = db_rows(migrated, "SELECT avatar_path FROM accounts WHERE handle = 'gleb'")[
        0
    ][0]
    assert first and first.endswith(".webp")
    first_file = migrated.avatars_dir / first
    assert first_file.exists()
    with Image.open(first_file) as image:
        assert image.format == "WEBP"
        assert image.size == (migrated.avatar_size, migrated.avatar_size)

    served = client.get(f"/avatars/{first}")
    assert served.status_code == 200
    assert served.headers["content-type"] == "image/webp"

    page = client.get("/settings")
    response = client.post(
        "/settings/profile",
        data={
            "display_name": "Глеб",
            "bio": "",
            "accent_color": "#533483",
            "csrf_token": csrf(page.text),
        },
        files={"avatar": ("photo2.png", make_png(color=(10, 99, 200)), "image/png")},
        follow_redirects=False,
    )
    assert response.status_code == 303
    second = db_rows(
        migrated, "SELECT avatar_path FROM accounts WHERE handle = 'gleb'"
    )[0][0]
    assert second != first
    assert (migrated.avatars_dir / second).exists()
    assert not first_file.exists()
    assert client.get("/profile/gleb").text.count(f"/avatars/{second}") >= 1


def test_avatar_rejects_non_image(register, client, csrf, migrated):
    register()
    page = client.get("/settings")
    response = client.post(
        "/settings/profile",
        data={
            "display_name": "Глеб",
            "bio": "",
            "accent_color": "#533483",
            "csrf_token": csrf(page.text),
        },
        files={"avatar": ("not-image.png", b"definitely not an image", "image/png")},
    )
    assert response.status_code == 400
    assert "Не удалось прочитать изображение" in response.text
    assert (
        db_rows(migrated, "SELECT avatar_path FROM accounts WHERE handle = 'gleb'")[0][
            0
        ]
        is None
    )
    assert list(migrated.avatars_dir.iterdir()) == []


def test_avatar_rejects_too_large(register, client, csrf, migrated):
    register()
    page = client.get("/settings")
    oversized = b"\x00" * (migrated.avatar_max_bytes + 1)
    response = client.post(
        "/settings/profile",
        data={
            "display_name": "Глеб",
            "bio": "",
            "accent_color": "#533483",
            "csrf_token": csrf(page.text),
        },
        files={"avatar": ("huge.png", oversized, "image/png")},
    )
    assert response.status_code == 400
    assert "Больше" in response.text or "больше" in response.text
    assert list(migrated.avatars_dir.iterdir()) == []


# --- смена пароля ---


def test_change_password(register, client, csrf):
    register(password="password123")
    page = client.get("/settings")

    wrong = client.post(
        "/settings/password",
        data={
            "current_password": "nope",
            "new_password": "newpassword456",
            "new_password_repeat": "newpassword456",
            "csrf_token": csrf(page.text),
        },
    )
    assert wrong.status_code == 400
    assert "Текущий пароль неверный" in wrong.text

    changed = client.post(
        "/settings/password",
        data={
            "current_password": "password123",
            "new_password": "newpassword456",
            "new_password_repeat": "newpassword456",
            "csrf_token": csrf(wrong.text),
        },
        follow_redirects=False,
    )
    assert changed.status_code == 303
    assert changed.headers["location"] == "/settings?saved=password"

    logout = client.post(
        "/logout",
        data={"csrf_token": csrf(client.get("/settings").text)},
        follow_redirects=False,
    )
    assert logout.status_code == 303

    page = client.get("/login")
    old = client.post(
        "/login",
        data={
            "handle": "gleb",
            "password": "password123",
            "csrf_token": csrf(page.text),
        },
    )
    assert old.status_code == 401

    new = client.post(
        "/login",
        data={
            "handle": "gleb",
            "password": "newpassword456",
            "csrf_token": csrf(old.text),
        },
        follow_redirects=False,
    )
    assert new.status_code == 303


def test_settings_requires_csrf(register, client):
    register()
    response = client.post(
        "/settings/profile",
        data={"display_name": "X", "bio": "", "accent_color": "#123456"},
    )
    assert response.status_code == 403
