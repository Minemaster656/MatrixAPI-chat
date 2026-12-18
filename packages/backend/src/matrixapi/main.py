from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from starlette.middleware.sessions import SessionMiddleware

from matrixapi.api import auth, bots, messages, pages, profiles, ws_bot, ws_human
from matrixapi.core.config import get_settings
from matrixapi.core.templating import PACKAGE_DIR
from matrixapi.db.engine import create_engine, create_session_factory
from matrixapi.db.models import Location
from matrixapi.db.seed import seed
from matrixapi.realtime.hub import Hub
from matrixapi.realtime.turn_events import announce_turn
from matrixapi.realtime.turns import TurnManager


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.ensure_dirs()

    engine = create_engine(settings.database_url)
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)
    app.state.hub = Hub()
    app.state.turns = TurnManager(settings.turn_timeout)

    async def on_turn_expire(location_id: int) -> None:
        await announce_turn(app.state.hub, app.state.turns, location_id)

    app.state.turns.on_expire = on_turn_expire

    async with app.state.session_factory() as session:
        await seed(session)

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

    app.mount("/static", StaticFiles(directory=PACKAGE_DIR / "static"), name="static")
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
        async with request.app.state.session_factory() as session:
            count = await session.scalar(select(func.count()).select_from(Location))
        return {"status": "ok", "locations": count or 0}

    return app


app = create_app()


def run() -> None:
    import uvicorn

    uvicorn.run(
        "matrixapi.main:app",
        host="127.0.0.1",
        port=33217,
        reload=True,
    )
