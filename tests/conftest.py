import re
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from matrixapi.core.config import get_settings
from matrixapi.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[1] / "packages" / "backend"

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("MATRIXAPI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("MATRIXAPI_SECRET_KEY", "test-secret")
    get_settings.cache_clear()
    current = get_settings()
    current.ensure_dirs()
    yield current
    get_settings.cache_clear()


@pytest.fixture
def migrated(settings):
    """Накатывает миграции на временную БД — как в проде, без create_all."""
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", settings.database_url)
    command.upgrade(cfg, "head")
    return settings


@pytest.fixture
def client(migrated):
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def csrf():
    """Достаёт CSRF-токен из отрендеренной страницы с формой."""

    def _extract(html: str) -> str:
        match = CSRF_RE.search(html)
        assert match, "csrf_token не найден в HTML"
        return match.group(1)

    return _extract


@pytest.fixture
def register(client, csrf):
    """Регистрирует человека и логинит его в client (сессия остаётся)."""

    def _register(
        handle: str = "gleb",
        display_name: str = "Глеб",
        password: str = "password123",
    ):
        page = client.get("/register")
        token = csrf(page.text)
        return client.post(
            "/register",
            data={
                "handle": handle,
                "display_name": display_name,
                "password": password,
                "password_repeat": password,
                "csrf_token": token,
            },
            follow_redirects=False,
        )

    return _register
