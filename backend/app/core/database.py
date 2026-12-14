from __future__ import annotations

from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.settings import get_database_path


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    engine = create_engine(
        f"sqlite:///{get_database_path().as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 15},
        pool_pre_ping=True,
    )
    @event.listens_for(engine, "connect")
    def initialize_connection(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=15000")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()
    return engine


def get_session() -> Generator[Session, None, None]:
    session = sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()
