"""Загрузка и дополнение ``.env`` файла для generic-бота."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ENV_DEFAULTS: dict[str, str] = {
    "MATRIXAPI_WS_URL": "ws://localhost:33217/ws/bot",
    "MATRIXAPI_BOT_TOKEN": "mtx_...",
    "LLM_BASE_URL": "http://localhost:9931",
    "LLM_MODEL": "llm",
    "LLM_SUMMARY_MODEL": "llm",
    "LLM_EMBEDDING_MODEL": "embeddinggemma2",
    "LOG_LEVEL": "INFO",
}

DEFAULT_ENV_CONTENT = """\
# MatrixAPI бот
MATRIXAPI_WS_URL=ws://localhost:33217/ws/bot
MATRIXAPI_BOT_TOKEN=mtx_...

# OpenAI-совместимая модель (llama.cpp и др.)
LLM_BASE_URL=http://localhost:9931
LLM_MODEL=llm
# Отдельная модель для фонового сжатия памяти (по умолчанию = LLM_MODEL).
LLM_SUMMARY_MODEL=llm
LLM_EMBEDDING_MODEL=embeddinggemma2

LOG_LEVEL=INFO
"""


def _env_keys(text: str) -> set[str]:
    """Ключи, реально заданные в .env (комментарии и пустые строки — мимо)."""
    keys: set[str] = set()
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key = line.split("=", 1)[0].strip()
        if key:
            keys.add(key)
    return keys


def ensure_env(path: Path) -> list[str]:
    """Создаёт ``.env`` или дописывает в него недостающие ключи.

    Возвращает список добавленных ключей. Существующие значения и
    комментарии не трогаются.
    """
    path.parent.mkdir(parents=True, exist_ok=True)

    if not path.exists() or not path.read_text(encoding="utf-8").strip():
        path.write_text(DEFAULT_ENV_CONTENT, encoding="utf-8")
        return list(ENV_DEFAULTS)

    text = path.read_text(encoding="utf-8")
    missing = [key for key in ENV_DEFAULTS if key not in _env_keys(text)]
    if not missing:
        return []

    suffix = "" if text.endswith("\n") else "\n"
    block = (
        "\n# --- добавлено автоматически ---\n"
        + "\n".join(f"{key}={ENV_DEFAULTS[key]}" for key in missing)
        + "\n"
    )
    path.write_text(text + suffix + block, encoding="utf-8")
    return missing


def load_env(path: Path) -> Path:
    """Загружает переменные окружения из ``.env`` (не перетирая среду)."""
    load_dotenv(path, override=False)
    return path


def getenv(key: str, default: str | None = None) -> str | None:
    return os.environ.get(key, default)
