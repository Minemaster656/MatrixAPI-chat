import base64
import io
import json
import re
import sqlite3

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from matrixapi.main import create_app
from matrixapi.services.world import WorldError, load_world

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
TOKEN_RE = re.compile(r'<pre class="token-box">\s*(mtx_[A-Za-z0-9_-]+)\s*</pre>')


def csrf_of(html: str) -> str:
    match = CSRF_RE.search(html)
    assert match, "csrf_token не найден"
    return match.group(1)


def make_png(width: int = 64, height: int = 48, color=(20, 120, 200)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, format="PNG")
    return buffer.getvalue()


def tiny_png_data_uri() -> str:
    return "data:image/png;base64," + base64.b64encode(make_png(4, 4)).decode()


def db_rows(migrated, query: str, params: tuple = ()) -> list[tuple]:
    db = sqlite3.connect(migrated.data_dir / "matrixapi.db")
    try:
        return db.execute(query, params).fetchall()
    finally:
        db.close()


def write_json(path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def register_user(client, handle: str = "gleb", display_name: str = "Глеб"):
    page = client.get("/register")
    return client.post(
        "/register",
        data={
            "handle": handle,
            "display_name": display_name,
            "password": "password123",
            "password_repeat": "password123",
            "csrf_token": csrf_of(page.text),
        },
        follow_redirects=False,
    )


def create_bot(client, handle: str = "botty", display_name: str = "Ботти", **extra):
    page = client.get("/bots")
    data = {
        "handle": handle,
        "display_name": display_name,
        "accent_color": "#33aa55",
        "csrf_token": csrf_of(page.text),
    }
    data.update(extra.pop("data", {}))
    return client.post(
        "/bots",
        data=data,
        files=extra.pop("files", None),
        follow_redirects=False,
    )


def bot_id(migrated, handle: str) -> int:
    return db_rows(
        migrated,
        "SELECT id FROM accounts WHERE kind = 'bot' AND handle = ?",
        (handle,),
    )[0][0]


# --- редакторы с обрезкой аватара ---


def test_settings_page_has_avatar_crop_ui_and_script(register, client):
    register()
    page = client.get("/settings")
    assert page.status_code == 200
    assert "data-avatar-crop" in page.text
    assert "data-avatar-canvas" in page.text
    assert "js/avatar-crop.js" in page.text
    assert "data-avatar-zoom" in page.text

    script = client.get("/static/js/avatar-crop.js")
    assert script.status_code == 200
    assert "renderOutput" in script.text
    assert "toBlob" in script.text


def test_bots_page_has_avatar_crop_ui(register, client):
    register()
    page = client.get("/bots")
    assert page.status_code == 200
    assert "data-avatar-crop" in page.text
    assert "data-avatar-canvas" in page.text
    assert "js/avatar-crop.js" in page.text


# --- иконки локаций-картинки ---


def test_location_image_icons_validation_and_rendering(
    register, client, migrated, settings
):
    data_uri = tiny_png_data_uri()
    url = "https://example.com/icon.png"

    locations_dir = settings.locations_dir
    square_path = locations_dir / "square.json"
    tavern_path = locations_dir / "tavern.json"
    square = json.loads(square_path.read_text("utf-8"))
    tavern = json.loads(tavern_path.read_text("utf-8"))
    square["icon"] = data_uri
    tavern["icon"] = url
    write_json(square_path, square)
    write_json(tavern_path, tavern)
    edges = json.loads((locations_dir / "edges.json").read_text("utf-8"))
    # Добавим выход с иконкой-картинкой, чтобы шаблон тоже его отрисовал.
    world = load_world(locations_dir)
    assert world.get("square").icon == data_uri
    assert world.get("tavern").icon == url

    # Просто base64 PNG без data:-префикса тоже принимается.
    raw_png = dict(square, icon=base64.b64encode(make_png(4, 4)).decode())
    write_json(square_path, raw_png)
    raw_world = load_world(locations_dir)
    assert raw_world.get("square").icon == raw_png["icon"]
    write_json(square_path, square)

    # Некорректный data URI отклоняется.
    bad = dict(square, icon="data:image/png;base64,not base64!")
    write_json(square_path, bad)
    with pytest.raises(WorldError, match="иконка"):
        load_world(locations_dir)
    write_json(square_path, square)

    with TestClient(create_app()) as fresh:
        register_user(fresh, handle="alice", display_name="Алиса")
        play = fresh.get("/play")
        assert play.status_code == 200
        assert '<img class="loc-icon-img' in play.text
        assert data_uri in play.text

        profile = fresh.get("/profile/alice")
        assert profile.status_code == 200
        assert '<img class="loc-icon-img' in profile.text
        assert data_uri in profile.text
    # edges не изменяем — проверяем только, что JSON остался валидным
    assert isinstance(edges, dict)


def test_image_icon_renders_as_img_in_bot_list(register, client, migrated, settings):
    register()
    create_bot(client)
    locations_dir = settings.locations_dir
    square_path = locations_dir / "square.json"
    square = json.loads(square_path.read_text("utf-8"))
    square["icon"] = tiny_png_data_uri()
    write_json(square_path, square)

    with TestClient(create_app()) as fresh:
        page = fresh.get("/login")
        response = fresh.post(
            "/login",
            data={
                "handle": "gleb",
                "password": "password123",
                "csrf_token": csrf_of(page.text),
            },
            follow_redirects=False,
        )
        assert response.status_code == 303
        bots_page = fresh.get("/bots")
        assert bots_page.status_code == 200
        assert '<img class="loc-icon-img' in bots_page.text
        assert square["icon"] in bots_page.text


# --- статика из data_dir/static ---


def test_static_serves_instance_data_dir_and_builtin(register, client, settings):
    settings.static_dir.mkdir(parents=True, exist_ok=True)
    (settings.static_dir / "custom.txt").write_text("instance-file", encoding="utf-8")
    builtin = client.get("/static/js/avatar-crop.js")
    assert builtin.status_code == 200
    assert "data-avatar-crop" in builtin.text

    custom = client.get("/static/custom.txt")
    assert custom.status_code == 200
    assert custom.text == "instance-file"

    # Файл из data_dir/static имеет приоритет над встроенным.
    override = settings.static_dir / "override.css"
    override.write_text("/* override */", encoding="utf-8")
    (settings.static_dir / "css").mkdir(exist_ok=True)
    (settings.static_dir / "css" / "base.css").write_text(
        "/* instance base */", encoding="utf-8"
    )
    served = client.get("/static/css/base.css")
    assert served.status_code == 200
    assert served.text == "/* instance base */"


# --- аватар и редактирование бота ---


def test_bot_create_with_avatar_and_edit(register, client, migrated, settings):
    register()
    created = create_bot(
        client,
        files={"avatar": ("bot.png", make_png(), "image/png")},
    )
    assert created.status_code == 200
    assert TOKEN_RE.search(created.text)
    account_id = bot_id(migrated, "botty")

    row = db_rows(
        migrated,
        "SELECT avatar_path, display_name, bio, accent_color FROM accounts WHERE id = ?",
        (account_id,),
    )[0]
    first_avatar, display_name, bio, accent_color = row
    assert first_avatar and first_avatar.endswith(".webp")
    assert display_name == "Ботти"
    assert bio == ""
    assert accent_color == "#33aa55"
    first_file = settings.avatars_dir / first_avatar
    assert first_file.exists()
    with Image.open(first_file) as image:
        assert image.format == "WEBP"
        assert image.size == (settings.avatar_size, settings.avatar_size)

    edit_page = client.get(f"/bots/{account_id}/edit")
    assert edit_page.status_code == 200
    assert "Редактирование бота" in edit_page.text
    assert "data-avatar-crop" in edit_page.text
    assert first_avatar in edit_page.text
    assert f'action="/bots/{account_id}/edit"' in edit_page.text

    token = csrf_of(edit_page.text)
    updated = client.post(
        f"/bots/{account_id}/edit",
        data={
            "display_name": "Новое имя бота",
            "bio": "Описание",
            "accent_color": "#AA1122",
            "csrf_token": token,
        },
        follow_redirects=False,
    )
    assert updated.status_code == 303
    assert updated.headers["location"] == "/bots?saved=bot"
    row = db_rows(
        migrated,
        "SELECT avatar_path, display_name, bio, accent_color FROM accounts WHERE id = ?",
        (account_id,),
    )[0]
    assert row == (first_avatar, "Новое имя бота", "Описание", "#aa1122")
    assert "Бот сохранён" in client.get("/bots?saved=bot").text

    edit_page = client.get(f"/bots/{account_id}/edit")
    replaced = client.post(
        f"/bots/{account_id}/edit",
        data={
            "display_name": "Новое имя бота",
            "bio": "Описание",
            "accent_color": "#aa1122",
            "csrf_token": csrf_of(edit_page.text),
        },
        files={"avatar": ("new.png", make_png(color=(90, 10, 10)), "image/png")},
        follow_redirects=False,
    )
    assert replaced.status_code == 303
    second_avatar = db_rows(
        migrated, "SELECT avatar_path FROM accounts WHERE id = ?", (account_id,)
    )[0][0]
    assert second_avatar != first_avatar
    assert (settings.avatars_dir / second_avatar).exists()
    assert not first_file.exists()

    # Ошибка валидации не меняет бота и не оставляет мусорных аватаров.
    before = sorted(p.name for p in settings.avatars_dir.iterdir())
    bad = client.post(
        f"/bots/{account_id}/edit",
        data={
            "display_name": "Другое",
            "bio": "",
            "accent_color": "red",
            "csrf_token": csrf_of(client.get(f"/bots/{account_id}/edit").text),
        },
        files={"avatar": ("bad.png", make_png(), "image/png")},
    )
    assert bad.status_code == 400
    assert "#rrggbb" in bad.text
    assert db_rows(
        migrated,
        "SELECT avatar_path, display_name FROM accounts WHERE id = ?",
        (account_id,),
    )[0] == (second_avatar, "Новое имя бота")
    assert sorted(p.name for p in settings.avatars_dir.iterdir()) == before


def test_bot_edit_ownership_and_invalid_avatar_cleanup(register, client, migrated):
    register(handle="alice", display_name="Алиса")
    created = create_bot(client, handle="helper")
    assert created.status_code == 200
    account_id = bot_id(migrated, "helper")

    register(handle="bob", display_name="Боб")
    assert client.get(f"/bots/{account_id}/edit").status_code == 404
    page = client.get("/bots")
    response = client.post(
        f"/bots/{account_id}/edit",
        data={
            "display_name": "Чужой",
            "bio": "",
            "accent_color": "#123456",
            "csrf_token": csrf_of(page.text),
        },
    )
    assert response.status_code == 404

    # Ошибка создания бота с аватаром не оставляет файл аватара.
    files_before = (
        set(migrated.avatars_dir.iterdir()) if migrated.avatars_dir.exists() else set()
    )
    failed = create_bot(
        client,
        handle="ab",
        files={"avatar": ("bot.png", make_png(), "image/png")},
    )
    assert failed.status_code == 400
    files_after = (
        set(migrated.avatars_dir.iterdir()) if migrated.avatars_dir.exists() else set()
    )
    assert files_after == files_before
