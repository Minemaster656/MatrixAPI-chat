"""Движок и фабрика сессий.

PRAGMA'ы и (в будущем) загрузка расширений SQLite делаются в одном
`connect`-листенере, чтобы настройки применялись к каждому соединению.
"""

import sqlite3

from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


def _raw_sqlite_connection(dbapi_connection) -> sqlite3.Connection:
    """Достаёт настоящий sqlite3.Connection из-под async-обёрток SQLAlchemy.

    Цепочка: AsyncAdapt_aiosqlite_connection -> aiosqlite.Connection -> sqlite3.Connection.
    """
    connection = dbapi_connection
    for _ in range(4):
        if isinstance(connection, sqlite3.Connection):
            return connection
        nested = getattr(connection, "driver_connection", None)
        if nested is None:
            nested = getattr(connection, "_conn", None)
        if nested is None or nested is connection:
            break
        connection = nested
    raise RuntimeError(
        f"Не удалось добраться до sqlite3.Connection: {dbapi_connection!r}"
    )


def _on_connect(dbapi_connection, connection_record) -> None:
    raw = _raw_sqlite_connection(dbapi_connection)
    raw.execute("PRAGMA journal_mode=WAL")
    raw.execute("PRAGMA foreign_keys=ON")
    raw.execute("PRAGMA busy_timeout=5000")


def create_engine(database_url: str, *, echo: bool = False) -> AsyncEngine:
    engine = create_async_engine(database_url, echo=echo)
    event.listen(engine.sync_engine, "connect", _on_connect)
    return engine


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)
