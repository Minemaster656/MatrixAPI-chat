"""Память generic-бота: окно последних сообщений, пересказы и персонажи."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger("generic_bot.memory")

MEMORY_VERSION = 1
MEMORY_FILENAME = "memory.json"


@dataclass
class StoredMessage:
    """Сообщение, сохранённое в памяти бота."""

    author: str
    text: str
    kind: str = "say"
    author_id: int | None = None
    is_bot: bool = False

    def to_prompt_line(self) -> str:
        text = self.text.strip()
        if self.is_bot:
            return f"Ты: {text}"
        name = self.author or "Система"
        if self.kind == "emote":
            return f"{name}: *{text}*"
        return f"{name}: {text}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "author": self.author,
            "text": self.text,
            "kind": self.kind,
            "author_id": self.author_id,
            "is_bot": self.is_bot,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> StoredMessage:
        author_id = data.get("author_id")
        return cls(
            author=str(data.get("author") or ""),
            text=str(data.get("text") or ""),
            kind=str(data.get("kind") or "say"),
            author_id=int(author_id) if author_id is not None else None,
            is_bot=bool(data.get("is_bot", False)),
        )


@dataclass
class Memory:
    """Состояние памяти, живущее в ``<data-dir>/memory.json``.

    ``recent`` — хронологическое окно сообщений. ``last_turn_index`` — граница:
    всё до неё уже отвечено и может сжиматься, всё начиная с неё — дельта
    с предыдущего хода.
    """

    path: Path
    version: int = MEMORY_VERSION
    summaries: list[str] = field(default_factory=list)
    recent: list[StoredMessage] = field(default_factory=list)
    last_turn_index: int = 0
    characters: dict[str, str] = field(default_factory=dict)

    # --- изменение ---

    def add_message(self, message: StoredMessage, *, bio: str = "") -> None:
        self.recent.append(message)
        if message.author and bio.strip() and not message.is_bot:
            self.characters[message.author] = bio.strip()

    def finish_turn(self, reply: str, delta_len: int) -> None:
        """Ставит ответ сразу после дельты, которую он закрывает.

        Сообщения, пришедшие во время генерации, остаются после ответа и
        становятся новой дельтой.
        """
        insert_at = self.last_turn_index + max(0, delta_len)
        self.recent.insert(insert_at, StoredMessage(author="", text=reply, is_bot=True))
        self.last_turn_index = insert_at + 1

    def pop_front(self, count: int) -> list[StoredMessage]:
        chunk = self.recent[:count]
        del self.recent[:count]
        self.last_turn_index = max(0, self.last_turn_index - count)
        return chunk

    def merge_last_summaries(self, merged: str) -> None:
        self.summaries[-2:] = [merged]

    # --- чтение ---

    def delta(self) -> list[StoredMessage]:
        """Сообщения с предыдущего хода бота."""
        return self.recent[self.last_turn_index :]

    def older(self) -> list[StoredMessage]:
        """Последние сообщения до дельты."""
        return self.recent[: self.last_turn_index]

    def compressible_count(self) -> int:
        """Сколько сообщений можно сжимать, не задевая дельту."""
        return self.last_turn_index

    def peek_chunk(self, limit: int, chunk_size: int) -> list[StoredMessage]:
        """Самый старый чанк, если отвеченных сообщений больше ``limit``."""
        if self.last_turn_index <= limit:
            return []
        return self.recent[: min(chunk_size, self.last_turn_index)]

    def last_summaries_pair(self, max_chunks: int) -> tuple[str, str] | None:
        if len(self.summaries) <= max_chunks:
            return None
        return self.summaries[-2], self.summaries[-1]

    def participants(self) -> dict[str, str]:
        """Персонажи, участвующие в текущем окне диалога."""
        result: dict[str, str] = {}
        for message in self.recent:
            if message.is_bot or not message.author:
                continue
            result.setdefault(message.author, self.characters.get(message.author, ""))
        return result

    # --- хранение ---

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "summaries": self.summaries,
            "recent": [message.to_dict() for message in self.recent],
            "last_turn_index": self.last_turn_index,
            "characters": self.characters,
        }

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        tmp.replace(self.path)


def ensure_memory(path: Path) -> Memory:
    """Загружает память; при отсутствии создаёт пустую."""
    path.parent.mkdir(parents=True, exist_ok=True)

    if not path.exists():
        memory = Memory(path=path)
        memory.save()
        return memory

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Не удалось прочитать {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path}: ожидался JSON-объект")

    version = data.get("version")
    if not isinstance(version, int):
        version = 0

    summaries_data = data.get("summaries") or []
    recent_data = data.get("recent") or []
    characters_data = data.get("characters") or {}
    if not isinstance(summaries_data, list):
        raise ValueError(f"{path}: summaries должен быть списком")
    if not isinstance(recent_data, list):
        raise ValueError(f"{path}: recent должен быть списком")
    if not isinstance(characters_data, dict):
        raise ValueError(f"{path}: characters должен быть объектом")

    memory = Memory(
        path=path,
        version=MEMORY_VERSION,
        summaries=[str(item) for item in summaries_data],
        recent=[
            StoredMessage.from_dict(item)
            for item in recent_data
            if isinstance(item, dict)
        ],
        last_turn_index=int(data.get("last_turn_index") or 0),
        characters={
            str(name): str(description) for name, description in characters_data.items()
        },
    )
    memory.last_turn_index = max(0, min(memory.last_turn_index, len(memory.recent)))

    if version > MEMORY_VERSION:
        logger.warning(
            "memory.json новее бота (версия %s > %s)", version, MEMORY_VERSION
        )
    elif version < MEMORY_VERSION:
        logger.warning("memory.json обновлён: версия %s → %s", version, MEMORY_VERSION)
        memory.save()

    return memory
