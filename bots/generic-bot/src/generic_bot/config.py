"""Конфигурация generic-бота: ``config.json`` в data-каталоге."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger("generic_bot.config")

CONFIG_VERSION = 1
CONFIG_FILENAME = "config.json"

DEFAULT_CONFIG: dict[str, Any] = {
    "version": CONFIG_VERSION,
    "system_prompt": (
        "Ты персонаж в текстовом ролевом чате MatrixAPI. "
        "Отвечай от первого лица, кратко и по существу, без markdown. "
        "Говори только когда пришёл твой ход."
    ),
    "character": {
        "name": "",
        "description": "",
    },
    "instructions": "",
    "history": {
        "limit": 10,
        "chunk_size": 4,
        "max_chunks": 5,
    },
    "characters": {},
}


@dataclass(frozen=True)
class HistorySettings:
    """Настройки окна памяти и фонового сжатия."""

    limit: int = 10
    chunk_size: int = 4
    max_chunks: int = 5

    def __post_init__(self) -> None:
        if self.limit < 1:
            raise ValueError("config.json: history.limit должен быть >= 1")
        if self.chunk_size < 1:
            raise ValueError("config.json: history.chunk_size должен быть >= 1")
        if self.max_chunks < 2:
            raise ValueError("config.json: history.max_chunks должен быть >= 2")


@dataclass(frozen=True)
class BotConfig:
    """Разобранный конфиг бота."""

    system_prompt: str
    character_name: str
    character_description: str
    instructions: str
    history: HistorySettings
    characters: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BotConfig:
        character = data.get("character", "")
        if isinstance(character, str):
            character_name = ""
            character_description = character
        elif isinstance(character, dict):
            character_name = str(character.get("name") or "")
            character_description = str(character.get("description") or "")
        else:
            character_name = ""
            character_description = ""

        history_data = data.get("history") or {}
        if not isinstance(history_data, dict):
            raise ValueError("config.json: history должен быть объектом")
        history = HistorySettings(
            limit=int(history_data.get("limit", 10)),
            chunk_size=int(history_data.get("chunk_size", 4)),
            max_chunks=int(history_data.get("max_chunks", 5)),
        )

        characters_data = data.get("characters") or {}
        if not isinstance(characters_data, dict):
            raise ValueError("config.json: characters должен быть объектом")
        characters = {
            str(name).strip(): str(description)
            for name, description in characters_data.items()
            if str(name).strip()
        }

        return cls(
            system_prompt=str(data.get("system_prompt") or "").strip(),
            character_name=character_name.strip(),
            character_description=character_description.strip(),
            instructions=str(data.get("instructions") or "").strip(),
            history=history,
            characters=characters,
        )


def _merge_defaults(
    current: dict[str, Any],
    defaults: dict[str, Any],
    prefix: str = "",
) -> list[str]:
    """Добавляет отсутствующие ключи из ``defaults``; возвращает их пути."""
    added: list[str] = []
    for key, default in defaults.items():
        path = f"{prefix}.{key}" if prefix else key
        if key not in current:
            current[key] = default
            added.append(path)
        elif isinstance(current[key], dict) and isinstance(default, dict):
            added.extend(_merge_defaults(current[key], default, path))
    return added


def ensure_config(path: Path) -> tuple[dict[str, Any], list[str]]:
    """Создаёт или дополняет ``config.json``.

    Возвращает разобранные данные и список добавленных ключей. Обновления
    версии и добавленные ключи логируются как предупреждения.
    """
    path.parent.mkdir(parents=True, exist_ok=True)

    if not path.exists():
        path.write_text(
            json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        logger.warning("Создан конфиг %s (версия %s)", path, CONFIG_VERSION)
        return json.loads(json.dumps(DEFAULT_CONFIG)), list(DEFAULT_CONFIG)

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Не удалось прочитать {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path}: ожидался JSON-объект")

    added = _merge_defaults(data, DEFAULT_CONFIG)

    version = data.get("version")
    if not isinstance(version, int):
        version = 0

    if version > CONFIG_VERSION:
        logger.warning(
            "config.json новее бота (версия %s > %s); лишние поля игнорируются",
            version,
            CONFIG_VERSION,
        )
    elif version < CONFIG_VERSION:
        data["version"] = CONFIG_VERSION
        logger.warning(
            "config.json обновлён: версия %s → %s; добавлены ключи: %s",
            version,
            CONFIG_VERSION,
            ", ".join(added) or "—",
        )
        added.append("version")

    if added:
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    return data, added
