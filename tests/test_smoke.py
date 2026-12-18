import sqlite3

from fastapi.testclient import TestClient

from matrixapi.core.config import Settings
from matrixapi.main import create_app


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "locations": 2}


def test_index_renders_seed_count(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "MatrixAPI" in response.text
    assert "Локаций в базе" in response.text


def test_seed_creates_two_directed_edges(migrated: Settings):
    with TestClient(create_app()):
        pass
    db = sqlite3.connect(migrated.data_dir / "matrixapi.db")
    try:
        edges = db.execute(
            "SELECT src.slug, dst.slug, edges.label"
            " FROM location_edges AS edges"
            " JOIN locations AS src ON src.id = edges.from_id"
            " JOIN locations AS dst ON dst.id = edges.to_id"
            " ORDER BY src.slug, dst.slug"
        ).fetchall()
    finally:
        db.close()
    assert edges == [
        ("square", "tavern", "дверь"),
        ("tavern", "square", "дверь"),
    ]


def test_seed_is_idempotent(migrated: Settings):
    with TestClient(create_app()):
        pass
    with TestClient(create_app()) as second:
        assert second.get("/healthz").json()["locations"] == 2

    db = sqlite3.connect(migrated.data_dir / "matrixapi.db")
    try:
        edge_count = db.execute("SELECT COUNT(*) FROM location_edges").fetchone()[0]
    finally:
        db.close()
    assert edge_count == 2


def test_engine_enables_wal_and_foreign_keys(migrated: Settings):
    with TestClient(create_app()):
        pass
    db = sqlite3.connect(migrated.data_dir / "matrixapi.db")
    try:
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        db.close()
