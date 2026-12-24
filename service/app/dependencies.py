"""FastAPI dependencies shared by the routers."""
from __future__ import annotations

from typing import Iterator, Literal

from erp_validation.engine import ValidationResult
from fastapi import Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from .config import Settings
from .db import Database
from .engine_bridge import run_for_session
from .repository import DocumentCardinalityError, IncompleteDatabase, check_single_documents

CalendarName = Literal["single", "double", "continuous"]


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_database(request: Request) -> Database:
    return request.app.state.database


def get_session(request: Request) -> Iterator[Session]:
    database: Database = request.app.state.database
    session = database.session()
    try:
        yield session
    finally:
        session.close()


def get_validation(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    calendar: CalendarName = Query("single", description="shift calendar used for capacity checks"),
) -> ValidationResult:
    try:
        return run_for_session(session, settings, calendar=calendar)
    except IncompleteDatabase as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def get_document_session(session: Session = Depends(get_session)) -> Session:
    """A session whose database holds one document of each type, or a 503.

    The document endpoints read the first row of each table; a database with two
    sales orders would answer about one of them without saying which.
    """
    try:
        check_single_documents(session)
    except DocumentCardinalityError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return session
