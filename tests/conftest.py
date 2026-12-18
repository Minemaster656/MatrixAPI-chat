from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from matrixapi.core.config import get_settings
from matrixapi.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[1] / "packages" / "backend"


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
