"""FastAPI application factory.

Start-up does two things: create the tables if they are missing, and run the
idempotent loader against the seed file so the service always serves the seed in
the repository. Both are safe to repeat.
"""
from __future__ import annotations

import logging
import math
import re
from contextlib import asynccontextmanager
from typing import Any, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError

from .config import Settings, get_settings
from .db import Database
from .loader import SeedLoadError, load_path
from .responses import RoundedJSONResponse
from .routers import documents, health, planning, query, validation

LOGGER = logging.getLogger("factory_api")

def _json_safe(value: Any) -> Any:
    """Make a validation-error payload encodable as strict JSON.

    FastAPI echoes the offending input in its 422 body; when that input is
    Infinity or NaN the echo itself is not JSON and the 422 becomes a 500.
    Non-finite floats are rendered as their names instead.
    """
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, Exception):
        return str(value)
    return value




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
    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        return RoundedJSONResponse(
            status_code=422, content={"detail": _json_safe(exc.errors())}
        )

    @app.middleware("http")
    async def reject_unknown_query_params(request: Request, call_next):
        """Unknown query parameters are a 422, not silently ignored.

        FastAPI drops query parameters the endpoint does not declare, so a
        misspelled lever (``?lead_time_day=9``) looked applied and was not.
        The declared set comes from the matched route itself, so it cannot
        drift from the endpoint signatures. Framework routes (/docs,
        /openapi.json) are left alone.
        """
        if request.query_params and not request.url.path.startswith(
            ("/docs", "/redoc", "/openapi.json")
        ):
            # declared parameters come from the OpenAPI document FastAPI
            # itself generates from the endpoint signatures, so the set
            # cannot drift from them
            declared = None
            for template, operations in app.openapi()["paths"].items():
                pattern = re.sub(r"\{[^}]+\}", r"[^/]+", template)
                if not re.fullmatch(pattern, request.url.path):
                    continue
                operation = operations.get(request.method.lower())
                if operation is None:
                    continue
                declared = {
                    parameter["name"]
                    for parameter in operation.get("parameters", [])
                    if parameter.get("in") == "query"
                }
                break
            if declared is not None:
                unknown = sorted(set(request.query_params) - declared)
                if unknown:
                    return RoundedJSONResponse(
                        status_code=422,
                        content={
                            "detail": (
                                "unknown query parameter(s): "
                                + ", ".join(unknown)
                            )
                        },
                    )
        return await call_next(request)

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
