"""Craft PrairieOps AI application entrypoint.

create_app() wires configuration, structured logging, CORS, the error
envelope, the /api/v1 routers and (when web/dist exists) the built SPA.
Run for development with:
    uvicorn api.app.main:app --reload --port 8000
"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.responses import FileResponse

from .config import Settings, get_settings
from .db import create_engine_for, create_session_factory
from .errors import install_error_handlers
from .logging_setup import RequestLoggingMiddleware, configure_logging
from .modules import api_router


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    log = configure_logging()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Agricultural intelligence platform API (demo). "
            "All P00 data is SYNTHETIC demo data from the seed fixture."
        ),
    )
    app.state.log = log
    app.state.settings = settings
    app.state.engine = create_engine_for(settings.database_url)
    app.state.session_factory = create_session_factory(engine=app.state.engine)

    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_methods=["*"],
            allow_headers=["*"],
        )
    app.add_middleware(RequestLoggingMiddleware, log=log)

    install_error_handlers(app)
    app.include_router(api_router)

    dist = Path(__file__).resolve().parents[2] / "web" / "dist"
    if dist.is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa(full_path: str) -> FileResponse:
            candidate = dist / full_path
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")

    return app


app = create_app()
