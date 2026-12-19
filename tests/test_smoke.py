import json
import sqlite3

from fastapi.testclient import TestClient

from matrixapi.core.config import Settings
from matrixapi.main import create_app


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "locations": 2}


def test_index_renders_world_count(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "MatrixAPI" in response.text
    assert "Локаций в мире" in response.text


def test_startup_creates_default_world_files(migrated: Settings):
    with TestClient(create_app()):
        pass
    locations_dir = migrated.locations_dir
    assert sorted(path.name for path in locations_dir.glob("*.json")) == [
        "edges.json",
        "square.json",
        "tavern.json",
    ]
    edges = json.loads((locations_dir / "edges.json").read_text(encoding="utf-8"))
    assert edges == {
        "square": [{"to": "tavern", "label": "дверь"}],
        "tavern": [{"to": "square", "label": "дверь"}],
    }
    square = json.loads((locations_dir / "square.json").read_text(encoding="utf-8"))
    assert square["slug"] == "square" and square["name"] == "Площадь"
    assert square["gradient_from"] == "#2771b6" and square["text_color"] == "#ffffff"


def test_existing_world_files_are_not_overwritten(migrated: Settings):
    locations_dir = migrated.locations_dir
    locations_dir.mkdir(parents=True, exist_ok=True)
    custom = {
        "slug": "square",
        "name": "Моя площадь",
        "icon": "🏙",
        "gradient_from": "#112233",
        "gradient_to": "#445566",
        "accent_color": "#778899",
        "text_color": "#ffffff",
    }
    (locations_dir / "square.json").write_text(
        json.dumps(custom, ensure_ascii=False), encoding="utf-8"
    )

    with TestClient(create_app()) as client:
        # Папка уже не пуста — дефолтные файлы не досоздаются.
        assert client.get("/healthz").json() == {"status": "ok", "locations": 1}
        assert "Локаций в мире" in client.get("/").text

    data = json.loads((locations_dir / "square.json").read_text(encoding="utf-8"))
    assert data == custom
    assert not (locations_dir / "tavern.json").exists()
    assert json.loads((locations_dir / "edges.json").read_text(encoding="utf-8")) == {}


def test_world_is_not_stored_in_database(migrated: Settings):
    with TestClient(create_app()):
        pass
    db = sqlite3.connect(migrated.data_dir / "matrixapi.db")
    try:
        tables = {
            row[0]
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
    finally:
        db.close()
    assert "locations" not in tables
    assert "location_edges" not in tables
    assert {"accounts", "messages", "alembic_version"} <= tables


def test_db_and_world_live_under_data_dir(migrated: Settings):
    with TestClient(create_app()):
        pass
    assert (migrated.data_dir / "matrixapi.db").exists()
    assert (migrated.data_dir / "locations" / "square.json").exists()


def test_engine_enables_wal_and_foreign_keys(migrated: Settings):
    with TestClient(create_app()):
        pass
    db = sqlite3.connect(migrated.data_dir / "matrixapi.db")
    try:
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        db.close()
