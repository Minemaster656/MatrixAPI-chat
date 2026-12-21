"""Репозиторий состояния ходов: сохранение и загрузка из БД.

Состояние очерёдности ходов по локациям дублируется в таблице
``location_turns``. При старте сервера оно не восстанавливается: соединений
ещё нет, а в очереди должны быть только онлайн-участники.
"""

from datetime import datetime, timezone

from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from matrixapi.db.models import LocationTurn


class TurnRepository:
    """Сохраняет и загружает состояние очерёдности ходов из ``location_turns``."""

    @staticmethod
    async def load(session: AsyncSession, location_slug: str) -> dict | None:
        row = await session.get(LocationTurn, location_slug)
        if row is None:
            return None
        deadline = row.deadline
        return {
            "order": list(row.order or []),
            "index": row.index,
            "deadline": deadline.timestamp() if deadline is not None else None,
            "skipped": list(row.skipped or []),
            "generation": row.generation,
        }

    @staticmethod
    async def load_all(
        session: AsyncSession,
    ) -> list[tuple[str, dict]]:
        result = await session.execute(select(LocationTurn))
        rows = result.scalars().all()
        out: list[tuple[str, dict]] = []
        for row in rows:
            deadline = row.deadline
            out.append(
                (
                    row.location_slug,
                    {
                        "order": list(row.order or []),
                        "index": row.index,
                        "deadline": (
                            deadline.timestamp() if deadline is not None else None
                        ),
                        "skipped": list(row.skipped or []),
                        "generation": row.generation,
                    },
                )
            )
        return out

    @staticmethod
    async def save(
        session: AsyncSession,
        location_slug: str,
        order: list[int],
        index: int | None,
        deadline: float | None,
        skipped: set[int],
        generation: int,
    ) -> None:
        await session.execute(
            delete(LocationTurn).where(LocationTurn.location_slug == location_slug)
        )
        await session.execute(
            insert(LocationTurn).values(
                location_slug=location_slug,
                order=order,
                index=index,
                deadline=(
                    datetime.fromtimestamp(deadline, tz=timezone.utc)
                    if deadline is not None
                    else None
                ),
                skipped=sorted(skipped),
                generation=generation,
            )
        )

    @staticmethod
    async def delete(session: AsyncSession, location_slug: str) -> None:
        await session.execute(
            delete(LocationTurn).where(LocationTurn.location_slug == location_slug)
        )
