"""Мир: локации и граф переходов из JSON-файлов.

Локации больше не хранятся в БД: каждая локация — отдельный файл
``<data>/locations/<slug>.json``, а направленные рёбра — ``edges.json``
в той же папке. Каталог загружается в память при старте приложения.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SLUG_RE = re.compile(r"^[a-z0-9_]{3,64}$")
HEX_COLOR_RE = re.compile(r"^#[0-9a-f]{6}$")
EDGES_FILENAME = "edges.json"
NAME_MAX = 64
ICON_MAX = 255
ICON_URL_MAX = 2048
ICON_DATA_MAX = 4 * 1024 * 1024
ICON_DATA_RE = re.compile(
    r"^data:image/(?:png|jpe?g|webp|gif);base64,[A-Za-z0-9+/]+={0,2}$",
    re.IGNORECASE,
)
ICON_RAW_PNG_PREFIX = "iVBORw0KGgo"
ICON_BASE64_RE = re.compile(r"^[A-Za-z0-9+/]+={0,2}$")
LABEL_MAX = 64


class WorldError(ValueError):
    """Ошибка загрузки или валидации файлов мира."""


@dataclass(frozen=True)
class Location:
    """Локация мира; визуальные параметры задаются в JSON-файле."""

    slug: str
    name: str
    icon: str | None = None
    gradient_from: str = "#2771b6"
    gradient_to: str = "#8246a8"
    accent_color: str = "#533483"
    text_color: str = "#ffffff"


@dataclass(frozen=True)
class Exit:
    """Направленный выход из локации."""

    to: str
    label: str | None = None


@dataclass(frozen=True)
class World:
    """Загруженный каталог мира."""

    locations: dict[str, Location]
    edges: dict[str, tuple[Exit, ...]]

    def get(self, slug: str | None) -> Location | None:
        if not slug:
            return None
        return self.locations.get(slug)

    def exits(self, slug: str) -> tuple[Exit, ...]:
        return self.edges.get(slug, ())

    def edge_exists(self, from_slug: str, to_slug: str) -> bool:
        return any(edge.to == to_slug for edge in self.exits(from_slug))

    def __len__(self) -> int:
        return len(self.locations)


DEFAULT_LOCATIONS: tuple[dict[str, Any], ...] = (
    {
        "slug": "square",
        "name": "Площадь",
        "icon": "🏙",
        "gradient_from": "#2771b6",
        "gradient_to": "#8246a8",
        "accent_color": "#533483",
        "text_color": "#ffffff",
    },
    {
        "slug": "tavern",
        "name": "Таверна",
        "icon": "🍺",
        "gradient_from": "#6b3f1d",
        "gradient_to": "#2b1608",
        "accent_color": "#c98b3a",
        "text_color": "#f5e6d3",
    },
)

DEFAULT_EDGES: dict[str, list[dict[str, str]]] = {
    "square": [{"to": "tavern", "label": "дверь"}],
    "tavern": [{"to": "square", "label": "дверь"}],
}


def _write_json(path: Path, data: Any) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def ensure_world_files(locations_dir: Path) -> None:
    """Создаёт папку мира и дефолтные файлы, не перезаписывая существующие."""
    locations_dir.mkdir(parents=True, exist_ok=True)
    existing = [
        path for path in locations_dir.glob("*.json") if path.name != EDGES_FILENAME
    ]
    if not existing:
        for data in DEFAULT_LOCATIONS:
            path = locations_dir / f"{data['slug']}.json"
            if not path.exists():
                _write_json(path, data)
    edges_path = locations_dir / EDGES_FILENAME
    if not edges_path.exists():
        _write_json(edges_path, DEFAULT_EDGES if not existing else {})


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise WorldError(f"Не удалось прочитать {path.name}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise WorldError(
            f"{path.name}: некорректный JSON (строка {exc.lineno}, колонка {exc.colno})"
        ) from exc


def _required_str(data: dict[str, Any], key: str, filename: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise WorldError(f"{filename}: поле {key!r} должно быть непустой строкой")
    return value.strip()


def is_raw_png_base64(icon: str | None) -> bool:
    """PNG, сохранённый в JSON просто base64-строкой без data:-префикса."""
    if not isinstance(icon, str):
        return False
    value = icon.strip()
    return value.startswith(ICON_RAW_PNG_PREFIX) and bool(ICON_BASE64_RE.match(value))


def is_image_icon(icon: str | None) -> bool:
    """Иконка-картинка: data:image/... (base64), URL/путь или raw PNG base64."""
    if not isinstance(icon, str):
        return False
    value = icon.strip()
    if is_raw_png_base64(value):
        return True
    return value.lower().startswith(("data:image/", "http://", "https://")) or (
        value.startswith("/")
    )


def icon_src(icon: str | None) -> str:
    """Значение для <img src>: raw PNG base64 дополняется data:-префиксом."""
    if isinstance(icon, str) and is_raw_png_base64(icon):
        return f"data:image/png;base64,{icon.strip()}"
    return icon or ""


def _color(data: dict[str, Any], key: str, filename: str) -> str:
    value = _required_str(data, key, filename).lower()
    if not HEX_COLOR_RE.match(value):
        raise WorldError(f"{filename}: поле {key!r} должно быть цветом #rrggbb")
    return value


def _validate_icon(value: Any, filename: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise WorldError(f"{filename}: поле 'icon' должно быть строкой или null")
    stripped = value.strip()
    if stripped.lower().startswith("data:"):
        if not ICON_DATA_RE.match(stripped):
            raise WorldError(
                f"{filename}: иконка должна быть data:image/png;base64,... "
                "(или другого растрового image/png|jpeg|webp|gif)"
            )
        if len(stripped) > ICON_DATA_MAX:
            raise WorldError(
                f"{filename}: иконка (base64) длиннее {ICON_DATA_MAX} символов"
            )
        return stripped
    if stripped.startswith(ICON_RAW_PNG_PREFIX):
        if not ICON_BASE64_RE.match(stripped):
            raise WorldError(f"{filename}: иконка содержит некорректный base64 PNG")
        if len(stripped) > ICON_DATA_MAX:
            raise WorldError(
                f"{filename}: иконка (base64) длиннее {ICON_DATA_MAX} символов"
            )
        return stripped
    if stripped.lower().startswith(("http://", "https://")) or stripped.startswith("/"):
        if len(stripped) > ICON_URL_MAX:
            raise WorldError(
                f"{filename}: ссылка-иконка длиннее {ICON_URL_MAX} символов"
            )
        return stripped
    if len(value) > ICON_MAX:
        raise WorldError(f"{filename}: иконка длиннее {ICON_MAX} символов")
    return value


def _load_location(path: Path) -> Location:
    data = _read_json(path)
    filename = path.name
    if not isinstance(data, dict):
        raise WorldError(f"{filename}: ожидался JSON-объект локации")
    slug = path.stem
    if not SLUG_RE.match(slug):
        raise WorldError(
            f"{filename}: имя файла должно быть slug из 3–64 символов "
            "(латиница, цифры и _)"
        )
    declared = data.get("slug")
    if declared is not None and declared != slug:
        raise WorldError(
            f"{filename}: slug {declared!r} не совпадает с именем файла {slug!r}"
        )
    name = _required_str(data, "name", filename)
    if len(name) > NAME_MAX:
        raise WorldError(f"{filename}: название длиннее {NAME_MAX} символов")
    icon = _validate_icon(data.get("icon"), filename)
    return Location(
        slug=slug,
        name=name,
        icon=icon,
        gradient_from=_color(data, "gradient_from", filename),
        gradient_to=_color(data, "gradient_to", filename),
        accent_color=_color(data, "accent_color", filename),
        text_color=_color(data, "text_color", filename),
    )


def _load_edges(
    path: Path, locations: dict[str, Location]
) -> dict[str, tuple[Exit, ...]]:
    data = _read_json(path)
    filename = path.name
    if not isinstance(data, dict):
        raise WorldError(f"{filename}: ожидался объект вида {{slug: [выходы]}}")
    edges: dict[str, tuple[Exit, ...]] = {}
    for from_slug, raw_items in data.items():
        if from_slug not in locations:
            raise WorldError(f"{filename}: ребро из неизвестной локации {from_slug!r}")
        if not isinstance(raw_items, list):
            raise WorldError(
                f"{filename}: выходы локации {from_slug!r} должны быть списком"
            )
        exits: list[Exit] = []
        seen: set[str] = set()
        for raw in raw_items:
            if not isinstance(raw, dict):
                raise WorldError(
                    f"{filename}: выход локации {from_slug!r} должен быть объектом"
                )
            to_slug = raw.get("to")
            if not isinstance(to_slug, str) or to_slug not in locations:
                raise WorldError(
                    f"{filename}: ребро {from_slug!r} ведёт в неизвестную локацию "
                    f"{to_slug!r}"
                )
            if to_slug == from_slug:
                raise WorldError(f"{filename}: ребро {from_slug!r} ведёт в саму себя")
            if to_slug in seen:
                raise WorldError(
                    f"{filename}: повторный выход {from_slug!r} -> {to_slug!r}"
                )
            seen.add(to_slug)
            label = raw.get("label")
            if label is not None:
                if not isinstance(label, str):
                    raise WorldError(
                        f"{filename}: label ребра {from_slug!r} -> {to_slug!r} "
                        "должен быть строкой или null"
                    )
                label = label.strip() or None
                if label is not None and len(label) > LABEL_MAX:
                    raise WorldError(
                        f"{filename}: label ребра {from_slug!r} -> {to_slug!r} "
                        f"длиннее {LABEL_MAX} символов"
                    )
            exits.append(Exit(to=to_slug, label=label))
        edges[from_slug] = tuple(exits)
    return edges


def load_world(locations_dir: Path) -> World:
    """Загружает и валидирует каталог локаций и граф переходов."""
    ensure_world_files(locations_dir)

    locations: dict[str, Location] = {}
    for path in sorted(locations_dir.glob("*.json")):
        if path.name == EDGES_FILENAME:
            continue
        location = _load_location(path)
        locations[location.slug] = location

    if not locations:
        raise WorldError(
            f"В {locations_dir} нет ни одного файла локации — добавьте хотя бы один"
        )

    edges = _load_edges(locations_dir / EDGES_FILENAME, locations)
    return World(locations=locations, edges=edges)
