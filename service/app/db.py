"""Database engine, session factory and the FastAPI dependency."""
from __future__ import annotations

import time
from typing import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """Declarative base for every table in the service."""


def build_engine(database_url: str) -> Engine:
    kwargs: dict = {"pool_pre_ping": True, "future": True}
    if database_url.startswith("sqlite"):
        # FastAPI serves requests from a thread pool; SQLite needs this.
        kwargs["connect_args"] = {"check_same_thread": False}
    return create_engine(database_url, **kwargs)


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


def create_all(engine: Engine) -> None:
    # imported here so the models register themselves before create_all runs
    from . import models  # noqa: F401

    Base.metadata.create_all(engine)


def ping(engine: Engine) -> bool:
    with engine.connect() as connection:
        return connection.execute(text("SELECT 1")).scalar_one() == 1


class Database:
    """Owns the engine and the session factory for one application instance."""

    def __init__(self, database_url: str) -> None:
        self.engine = build_engine(database_url)
        self.session_factory = build_session_factory(self.engine)

    def create_all(self, attempts: int = 15, delay: float = 2.0) -> None:
        """Create the schema, retrying while a database container is still starting."""
        last_error: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                create_all(self.engine)
                return
            except Exception as exc:  # pragma: no cover - only hit against a slow server
                last_error = exc
                if attempt == attempts:
                    break
                time.sleep(delay)
        raise RuntimeError(f"database not reachable after {attempts} attempts: {last_error}")

    def session(self) -> Session:
        return self.session_factory()

    def ping(self) -> bool:
        return ping(self.engine)

    def dispose(self) -> None:
        self.engine.dispose()


def session_dependency(database: Database):
    def dependency() -> Iterator[Session]:
        session = database.session()
        try:
            yield session
        finally:
            session.close()

    return dependency
