"""Настройки приложения и пути к данным."""

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_DATA_DIR = Path.home() / ".local" / "share" / "matrixapi"


class Settings(BaseSettings):
    """Конфигурация бэкенда. Все поля читаются из окружения с префиксом MATRIXAPI_."""

    model_config = SettingsConfigDict(
        env_prefix="MATRIXAPI_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    data_dir: Path = DEFAULT_DATA_DIR
    db_url: str | None = None
    secret_key: str = "dev-insecure-change-me"
    base_url: str = "http://localhost:33217"
    spawn_location: str = "square"

    session_cookie: str = "matrixapi_session"
    session_max_age: int = 60 * 60 * 24 * 30
    session_https_only: bool = False

    avatar_max_bytes: int = 8 * 1024 * 1024
    avatar_size: int = 512

    message_max_length: int = 2000
    turn_timeout: float = 300.0

    @field_validator("data_dir", mode="after")
    @classmethod
    def _expand_data_dir(cls, value: Path) -> Path:
        return value.expanduser()

    @property
    def database_url(self) -> str:
        if self.db_url:
            return self.db_url
        return f"sqlite+aiosqlite:///{self.data_dir / 'matrixapi.db'}"

    @property
    def avatars_dir(self) -> Path:
        return self.data_dir / "avatars"

    @property
    def locations_dir(self) -> Path:
        return self.data_dir / "locations"

    @property
    def static_dir(self) -> Path:
        """Пользовательская статика инстанса: отдаётся вместе со встроенной."""
        return self.data_dir / "static"

    @property
    def edges_file(self) -> Path:
        return self.locations_dir / "edges.json"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.avatars_dir.mkdir(parents=True, exist_ok=True)
        self.locations_dir.mkdir(parents=True, exist_ok=True)
        self.static_dir.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
