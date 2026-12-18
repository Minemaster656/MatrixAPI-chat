from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select

from matrixapi.core.config import get_settings
from matrixapi.db.engine import create_engine, create_session_factory
from matrixapi.db.models import Location
from matrixapi.db.seed import seed

PACKAGE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=PACKAGE_DIR / "templates")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.ensure_dirs()

    engine = create_engine(settings.database_url)
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)

    async with app.state.session_factory() as session:
        await seed(session)

    yield

    await engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(title="MatrixAPI", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=PACKAGE_DIR / "static"), name="static")

    @app.get("/healthz")
    async def healthz(request: Request) -> dict:
        async with request.app.state.session_factory() as session:
            count = await session.scalar(select(func.count()).select_from(Location))
        return {"status": "ok", "locations": count or 0}

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        async with request.app.state.session_factory() as session:
            count = await session.scalar(select(func.count()).select_from(Location))
        return templates.TemplateResponse(
            request, "index.html", {"location_count": count or 0}
        )

    return app


app = create_app()


def run() -> None:
    import uvicorn

    uvicorn.run("matrixapi.main:app", host="127.0.0.1", port=33217, reload=True)
