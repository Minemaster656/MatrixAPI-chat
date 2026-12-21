"""Настройки generic-бота из переменных окружения."""

from __future__ import annotations

import os


class Settings:
    def __init__(self) -> None:
        self.ws_url = os.environ.get("MATRIXAPI_WS_URL", "ws://localhost:33217/ws/bot")
        self.bot_token = os.environ.get("MATRIXAPI_BOT_TOKEN", "")
        self.llm_base_url = os.environ.get("LLM_BASE_URL", "http://localhost:9931")
        self.llm_model = os.environ.get("LLM_MODEL", "llm")
        self.llm_summary_model = os.environ.get("LLM_SUMMARY_MODEL", self.llm_model)
        self.llm_embedding_model = os.environ.get(
            "LLM_EMBEDDING_MODEL", "embeddinggemma2"
        )
        self.log_level = os.environ.get("LOG_LEVEL", "INFO")
