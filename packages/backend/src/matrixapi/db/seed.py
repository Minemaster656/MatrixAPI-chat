"""Сиды для отладки: две локации и связь между ними.

Идемпотентно: запускается на каждом старте, создаёт только отсутствующее.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from matrixapi.db.models import Location, LocationEdge

SEED_LOCATIONS: tuple[dict[str, str], ...] = (
    {
        "slug": "square",
        "name": "Площадь",
        "icon": "🏙",
        "gradient_from": "#2771b6",
        "gradient_to": "#8246a8",
        "accent_color": "#533483",
        "text_color": "#ffffff",
    },
    {
        "slug": "tavern",
        "name": "Таверна",
        "icon": "🍺",
        "gradient_from": "#6b3f1d",
        "gradient_to": "#2b1608",
        "accent_color": "#c98b3a",
        "text_color": "#f5e6d3",
    },
)

# Двусторонняя связь: сервис пишет две направленные строки.
SEED_EDGES: tuple[tuple[str, str, str], ...] = (
    ("square", "tavern", "дверь"),
    ("tavern", "square", "дверь"),
)


async def seed(session: AsyncSession) -> None:
    locations: dict[str, Location] = {}
    for data in SEED_LOCATIONS:
        location = await session.scalar(
            select(Location).where(Location.slug == data["slug"])
        )
        if location is None:
            location = Location(**data)
            session.add(location)
            await session.flush()
        locations[location.slug] = location

    for from_slug, to_slug, label in SEED_EDGES:
        source = locations.get(from_slug)
        target = locations.get(to_slug)
        if source is None or target is None:
            continue
        exists = await session.scalar(
            select(LocationEdge.id).where(
                LocationEdge.from_id == source.id,
                LocationEdge.to_id == target.id,
            )
        )
        if exists is None:
            session.add(LocationEdge(from_id=source.id, to_id=target.id, label=label))

    await session.commit()
