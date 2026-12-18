"""Мир: запросы по локациям и графу."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from matrixapi.db.models import Location, LocationEdge


async def get_location(session: AsyncSession, location_id: int) -> Location | None:
    return await session.get(Location, location_id)


async def get_location_by_slug(session: AsyncSession, slug: str) -> Location | None:
    return await session.scalar(select(Location).where(Location.slug == slug))


async def exits_for(session: AsyncSession, location_id: int) -> list[LocationEdge]:
    edges = await session.scalars(
        select(LocationEdge)
        .where(LocationEdge.from_id == location_id)
        .order_by(LocationEdge.id)
    )
    return list(edges.all())


async def edge_exists(session: AsyncSession, from_id: int, to_id: int) -> bool:
    found = await session.scalar(
        select(LocationEdge.id).where(
            LocationEdge.from_id == from_id,
            LocationEdge.to_id == to_id,
        )
    )
    return found is not None
