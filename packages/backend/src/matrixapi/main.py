from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, text
from starlette.middleware.sessions import SessionMiddleware

from matrixapi.api import auth, bots, messages, pages, profiles, ws_bot, ws_human
from matrixapi.core.config import get_settings
from matrixapi.core.templating import PACKAGE_DIR
from matrixapi.db.engine import create_engine, create_session_factory
from matrixapi.db.models import Account
from matrixapi.realtime.hub import Hub
from matrixapi.realtime.turn_events import announce_turn
from matrixapi.realtime.turns import TurnManager
from matrixapi.services.turns import TurnRepository
from matrixapi.services.world import load_world


class MultiStaticFiles(StaticFiles):
    """Отдаёт файл из первого каталога, в котором он есть.

    Порядок каталогов: сначала пользовательский ``<data_dir>/static`` (может
    переопределять встроенные файлы), затем встроенный ``matrixapi/static``.
    """

    def __init__(self, *directories: Path, **kwargs):
        dirs = [str(directory) for directory in directories]
        super().__init__(directory=dirs[0], check_dir=False, **kwargs)
        self.all_directories = dirs

    async def check_config(self) -> None:
        # Каталоги создаются в lifespan (ensure_dirs), а не при сборке приложения.
        return None


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.ensure_dirs()

    world = load_world(settings.locations_dir)
    if world.get(settings.spawn_location) is None:
        raise RuntimeError(
            f"Стартовая локация {settings.spawn_location!r} не найдена в "
            f"{settings.locations_dir}"
        )

    engine = create_engine(settings.database_url)
    app.state.settings = settings
    app.state.world = world
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)
    # Первое подключение сразу включает WAL/foreign_keys PRAGMA (listener connect).
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))
    app.state.hub = Hub()
    app.state.turns = TurnManager(settings.turn_timeout)

    async def on_expire(location: str) -> None:
        await announce_turn(app.state.hub, app.state.turns, location)

    app.state.turns.on_expire = on_expire

    # Восстановить состояние ходов из БД — таймер переживает перезапуск сервера.
    async with app.state.session_factory() as session:
        result = await session.execute(select(Account))
        accounts = {account.id: account for account in result.scalars().all()}
        for location_slug, data in await TurnRepository.load_all(session):
            app.state.turns.restore(location_slug, accounts, data)

    yield

    await app.state.turns.close()
    await engine.dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="MatrixAPI", lifespan=lifespan)
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key,
        session_cookie=settings.session_cookie,
        max_age=settings.session_max_age,
        same_site="lax",
        https_only=settings.session_https_only,
    )

    app.mount(
        "/static",
        MultiStaticFiles(settings.static_dir, PACKAGE_DIR / "static"),
        name="static",
    )
    # check_dir=False: папка создаётся в lifespan, а не при сборке приложения
    app.mount(
        "/avatars",
        StaticFiles(directory=settings.avatars_dir, check_dir=False),
        name="avatars",
    )

    app.include_router(pages.router)
    app.include_router(auth.router)
    app.include_router(profiles.router)
    app.include_router(bots.router)
    app.include_router(messages.router)
    app.include_router(ws_human.router)
    app.include_router(ws_bot.router)

    @app.get("/healthz")
    async def healthz(request: Request) -> dict:
        return {"status": "ok", "locations": len(request.app.state.world)}

    return app


app = create_app()


def run() -> None:
    """Совместимость: запускает CLI с аргументами."""
    from matrixapi.cli import main

    main()
