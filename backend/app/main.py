import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import all_routers
from app.config import get_settings
from app.db.app_db import init_app_db
from app.services.chat_service import close_abandoned_runs

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Bring the app database up to date. If it is not reachable the server still starts: /api/health shows why."""
    try:
        init_app_db()
        close_abandoned_runs()
    except Exception as e:  # noqa: BLE001
        logging.getLogger(__name__).error("App database not ready: %s", str(e).splitlines()[0])
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.2.0",
        lifespan=lifespan,
        description="Ask questions in natural language; LangGraph agents write SQL, run it, chart it and explain it.",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,  # login tokens travel in a header, not in cookies
        allow_methods=["*"],
        allow_headers=["*"],
    )
    for router in all_routers:
        app.include_router(router)
    return app


app = create_app()
