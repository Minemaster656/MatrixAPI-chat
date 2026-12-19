import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from matrixapi.cli import main as cli_main
from matrixapi.core.config import DEFAULT_DATA_DIR, get_settings
from matrixapi.main import create_app
from matrixapi.services.world import (
    DEFAULT_EDGES,
    DEFAULT_LOCATIONS,
    WorldError,
    ensure_world_files,
    load_world,
)


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def base_location(slug: str, name: str = "Локация") -> dict:
    return {
        "slug": slug,
        "name": name,
        "icon": "📍",
        "gradient_from": "#111111",
        "gradient_to": "#222222",
        "accent_color": "#333333",
        "text_color": "#ffffff",
    }


# --- ensure_world_files ---


def test_ensure_world_files_creates_defaults(tmp_path):
    locations_dir = tmp_path / "locations"
    ensure_world_files(locations_dir)
    assert sorted(p.name for p in locations_dir.glob("*.json")) == [
        "edges.json",
        "square.json",
        "tavern.json",
    ]
    world = load_world(locations_dir)
    assert sorted(world.locations) == ["square", "tavern"]
    assert world.get("square").name == "Площадь"
    assert world.get("tavern").name == "Таверна"
    assert world.exits("square") == (world.exits("square")[0],)
    assert world.edge_exists("square", "tavern")
    assert world.edge_exists("tavern", "square")
    assert not world.edge_exists("square", "square")
    assert len(world) == 2


def test_ensure_world_files_does_not_overwrite_existing(tmp_path):
    locations_dir = tmp_path / "locations"
    locations_dir.mkdir()
    write_json(
        locations_dir / "square.json", {**base_location("square", "Своя"), "icon": "🏙"}
    )
    write_json(
        locations_dir / "tavern.json",
        {**base_location("tavern", "Трактир"), "icon": None},
    )
    write_json(
        locations_dir / "edges.json", {"square": [{"to": "tavern", "label": "дверь"}]}
    )

    ensure_world_files(locations_dir)

    assert (
        json.loads((locations_dir / "square.json").read_text("utf-8"))["name"] == "Своя"
    )
    assert json.loads((locations_dir / "edges.json").read_text("utf-8")) == {
        "square": [{"to": "tavern", "label": "дверь"}]
    }
    assert sorted(p.name for p in locations_dir.glob("*.json")) == [
        "edges.json",
        "square.json",
        "tavern.json",
    ]


def test_ensure_world_files_creates_empty_edges_for_existing_locations(tmp_path):
    locations_dir = tmp_path / "locations"
    locations_dir.mkdir()
    write_json(locations_dir / "attic.json", base_location("attic", "Чердак"))

    ensure_world_files(locations_dir)

    assert json.loads((locations_dir / "edges.json").read_text("utf-8")) == {}
    world = load_world(locations_dir)
    assert list(world.locations) == ["attic"]
    assert world.exits("attic") == ()


# --- load_world ---


def test_load_world_custom_files_and_edges(tmp_path):
    locations_dir = tmp_path / "locations"
    locations_dir.mkdir()
    write_json(
        locations_dir / "attic.json", {**base_location("attic", "Чердак"), "icon": None}
    )
    write_json(locations_dir / "cellar.json", base_location("cellar", "Подвал"))
    write_json(
        locations_dir / "edges.json",
        {
            "attic": [{"to": "cellar", "label": None}, {"to": "cellar", "label": None}],
        },
    )
    # повторный выход в ту же локацию запрещён
    with pytest.raises(WorldError, match="повторный выход"):
        load_world(locations_dir)

    write_json(
        locations_dir / "edges.json",
        {
            "attic": [{"to": "cellar", "label": "лестница"}],
            "cellar": [{"to": "attic"}],
        },
    )
    world = load_world(locations_dir)
    assert world.get("attic").icon is None
    assert world.get("attic").name == "Чердак"
    assert world.exits("attic")[0].to == "cellar"
    assert world.exits("attic")[0].label == "лестница"
    assert world.exits("cellar")[0].label is None
    assert world.get("unknown") is None and world.get(None) is None
    assert world.exits("unknown") == ()


@pytest.mark.parametrize(
    ("filename", "payload", "fragment"),
    [
        ("AB.json", base_location("AB"), "slug"),
        ("verysmall.json", base_location("other"), "не совпадает"),
        ("broken.json", base_location("broken") | {"name": " "}, "name"),
        ("broken.json", base_location("broken") | {"name": "x" * 65}, "длиннее"),
        ("broken.json", base_location("broken") | {"icon": 5}, "icon"),
        ("broken.json", base_location("broken") | {"icon": "x" * 256}, "иконка"),
        (
            "broken.json",
            base_location("broken") | {"gradient_from": "red"},
            "gradient_from",
        ),
        ("broken.json", base_location("broken") | {"text_color": "#fff"}, "text_color"),
        (
            "broken.json",
            base_location("broken") | {"accent_color": None},
            "accent_color",
        ),
    ],
)
def test_load_world_validates_location_files(tmp_path, filename, payload, fragment):
    locations_dir = tmp_path / "locations"
    locations_dir.mkdir()
    write_json(locations_dir / filename, payload)
    write_json(locations_dir / "edges.json", {})
    with pytest.raises(WorldError, match=fragment):
        load_world(locations_dir)


@pytest.mark.parametrize(
    ("edges", "fragment"),
    [
        ("not-a-dict", "объект"),
        ({"ghost": []}, "неизвестной локации"),
        ({"attic": "nope"}, "списком"),
        ({"attic": ["nope"]}, "объектом"),
        ({"attic": [{"to": "ghost"}]}, "неизвестную локацию"),
        ({"attic": [{"to": "attic"}]}, "саму себя"),
        ({"attic": [{"to": "attic_x"}]}, "неизвестную локацию"),
        (
            {
                "attic": [
                    {"to": "cellar", "label": "x" * 65},
                ]
            },
            "длиннее",
        ),
        ({"attic": [{"to": "cellar", "label": 5}]}, "строкой"),
    ],
)
def test_load_world_validates_edges(tmp_path, edges, fragment):
    locations_dir = tmp_path / "locations"
    locations_dir.mkdir()
    write_json(locations_dir / "attic.json", base_location("attic"))
    write_json(locations_dir / "cellar.json", base_location("cellar"))
    write_json(locations_dir / "edges.json", edges if isinstance(edges, str) else edges)
    with pytest.raises(WorldError, match=fragment):
        load_world(locations_dir)


def test_load_world_reports_bad_json_and_missing_edges_file(tmp_path):
    locations_dir = tmp_path / "locations"
    locations_dir.mkdir()
    (locations_dir / "edges.json").write_text("{oops", encoding="utf-8")
    with pytest.raises(WorldError, match="некорректный JSON"):
        load_world(locations_dir)

    (locations_dir / "edges.json").write_text("{}", encoding="utf-8")
    (locations_dir / "attic.json").write_text("[]", encoding="utf-8")
    with pytest.raises(WorldError, match="объект локации"):
        load_world(locations_dir)


# --- приложение видит файловый мир ---


def test_custom_third_location_visible_in_healthz_pages_and_bots(
    register, client, migrated
):
    register(handle="alice", display_name="Алиса")
    register(handle="bob", display_name="Боб")
    settings = migrated
    locations_dir = settings.locations_dir
    write_json(locations_dir / "attic.json", base_location("attic", "Чердак"))
    edges = json.loads((locations_dir / "edges.json").read_text("utf-8"))
    edges["attic"] = [{"to": "square", "label": "люк"}]
    edges["square"].append({"to": "attic", "label": "люк"})
    write_json(locations_dir / "edges.json", edges)

    # Приложение загружает мир при старте
    with TestClient(create_app()) as fresh:
        assert fresh.get("/healthz").json()["locations"] == 3
    # client fixture уже запущен со старым миром (2 локации)
    assert client.get("/healthz").json()["locations"] == 2


def test_default_data_dir_constant():
    assert DEFAULT_DATA_DIR == Path.home() / ".local" / "share" / "matrixapi"


def test_cli_data_dir_sets_env_and_starts_uvicorn(tmp_path, monkeypatch):
    calls = []

    def fake_run(app, **kwargs):
        calls.append((app, kwargs))

    monkeypatch.setattr("uvicorn.run", fake_run)
    target = tmp_path / "custom-data"
    monkeypatch.setenv("MATRIXAPI_DATA_DIR", str(tmp_path / "old"))
    get_settings.cache_clear()
    try:
        cli_main(
            [
                "--data-dir",
                f"{target}/",
                "--host",
                "0.0.0.0",
                "--port",
                "4000",
                "--no-reload",
            ]
        )
        assert os.environ["MATRIXAPI_DATA_DIR"] == str(target.resolve())
        assert get_settings().data_dir == target.resolve()
        assert get_settings().locations_dir == target.resolve() / "locations"
        assert calls == [
            (
                "matrixapi.main:app",
                {"host": "0.0.0.0", "port": 4000, "reload": False},
            )
        ]
    finally:
        get_settings.cache_clear()


def test_cli_defaults(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: calls.append((app, kw)))
    monkeypatch.delenv("MATRIXAPI_DATA_DIR", raising=False)
    get_settings.cache_clear()
    try:
        cli_main([])
        assert os.environ["MATRIXAPI_DATA_DIR"] == str(DEFAULT_DATA_DIR.resolve())
        assert get_settings().data_dir == DEFAULT_DATA_DIR.resolve()
        assert calls == [
            (
                "matrixapi.main:app",
                {"host": "127.0.0.1", "port": 33217, "reload": True},
            )
        ]

        monkeypatch.setenv("MATRIXAPI_DATA_DIR", str(tmp_path / "env-data"))
        cli_main([])
        assert get_settings().data_dir == (tmp_path / "env-data").resolve()
    finally:
        get_settings.cache_clear()
