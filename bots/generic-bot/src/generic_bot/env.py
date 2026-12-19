"""Загрузка переменных окружения из .env файла для generic-бота."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

DEFAULT_ENV_CONTENT = """\
# MatrixAPI бот
MATRIXAPI_WS_URL=ws://localhost:33217/ws/bot
MATRIXAPI_BOT_TOKEN=mtx_...

# OpenAI-совместимая модель (llama.cpp и др.)
LLM_BASE_URL=http://localhost:9931
LLM_MODEL=llm
LLM_EMBEDDING_MODEL=embeddinggemma2

LOG_LEVEL=INFO
"""


def load_env(env_path: str | Path | None = None) -> Path:
    """Загружает переменные окружения из .env файла.

    Если путь не указан, файл не существует или пустой — генерирует шаблон в
    текущей директории (``.env``) и возвращает его путь.
    """
    path = Path(env_path) if env_path else Path(".env")

    if path.exists() and path.read_text(encoding="utf-8").strip():
        load_dotenv(path, override=False)
        return path

    # Файл отсутствует или пустой — генерируем шаблон.
    path.write_text(DEFAULT_ENV_CONTENT, encoding="utf-8")
    load_dotenv(path, override=False)
    return path


def getenv(key: str, default: str | None = None) -> str | None:
    return os.environ.get(key, default)
