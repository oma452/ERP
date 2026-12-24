"""FastAPI application factory.

Start-up does two things: create the tables if they are missing, and run the
idempotent loader against the seed file so the service always serves the seed in
the repository. Both are safe to repeat.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI

from .config import Settings, get_settings
from .db import Database
from .loader import SeedLoadError, load_path
from .responses import RoundedJSONResponse
from .routers import documents, health, planning, query, validation

LOGGER = logging.getLogger("factory_api")


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    settings = settings or get_settings()
    database = Database(settings.database_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        database.create_all()
        if settings.auto_seed:
            session = database.session()
            try:
                report = load_path(session, settings.seed_path)
                LOGGER.info(
                    "seed loaded from %s: %s created, %s updated",
                    report.seed,
                    report.created,
                    report.updated,
                )
                app.state.load_report = report.as_dict()
            except SeedLoadError as exc:
                LOGGER.error("seed load failed: %s", exc)
                app.state.load_report = {"error": str(exc)}
            finally:
                session.close()
        try:
            yield
        finally:
            database.dispose()

    app = FastAPI(
        title=settings.app_name,
        version=settings.version,
        summary="Read-only HTTP access to the synthetic factory seed and its validation engine.",
        default_response_class=RoundedJSONResponse,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.database = database
    app.state.load_report = None

    app.include_router(health.router)
    app.include_router(documents.router)
    app.include_router(validation.router)
    app.include_router(query.router)
    app.include_router(planning.router)

    @app.get("/", include_in_schema=False)
    def index() -> dict:
        return {
            "service": settings.app_name,
            "version": settings.version,
            "docs": "/docs",
            "endpoints": [
                "/health",
                "/documents",
                "/documents/{quotation|sales-order|material-request|work-order|quality-checkpoint|delivery-note}",
                "/validation",
                "/validation/rules",
                "/materials/requirement",
                "/materials/shortage",
                "/capacity",
                "/import-plan",
                "/query",
                "/query/capabilities",
                "/forecast",
                "/simulate",
                "/dashboard",
            ],
        }

    return app


app = create_app()
