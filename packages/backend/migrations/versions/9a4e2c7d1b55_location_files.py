"""Локации и рёбра переезжают в файлы; ссылки в БД — slug-строки.

Revision ID: 9a4e2c7d1b55
Revises: 3f9c1a6d2b70
Create Date: 2026-12-19 21:00:00.000000
"""

import json
from pathlib import Path
from typing import Any, Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "9a4e2c7d1b55"
down_revision: Union[str, Sequence[str], None] = "3f9c1a6d2b70"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _write_json(path: Path, data: Any) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _export_locations(connection) -> None:
    """Выгружает старые локации и рёбра в JSON, если файлов ещё нет."""
    from matrixapi.core.config import get_settings

    settings = get_settings()
    settings.ensure_dirs()
    locations_dir = settings.locations_dir
    existing = [
        path for path in locations_dir.glob("*.json") if path.name != "edges.json"
    ]
    if existing:
        return

    rows = connection.execute(
        sa.text(
            "SELECT slug, name, icon, gradient_from, gradient_to,"
            " accent_color, text_color FROM locations ORDER BY id"
        )
    ).mappings()
    locations = list(rows)
    if not locations:
        return

    for row in locations:
        _write_json(locations_dir / f"{row['slug']}.json", dict(row))

    edge_rows = connection.execute(
        sa.text(
            "SELECT source.slug AS from_slug, target.slug AS to_slug, e.label"
            " FROM location_edges e"
            " JOIN locations source ON source.id = e.from_id"
            " JOIN locations target ON target.id = e.to_id"
            " ORDER BY e.id"
        )
    ).mappings()
    edges: dict[str, list[dict[str, Any]]] = {}
    for row in edge_rows:
        item: dict[str, Any] = {"to": row["to_slug"]}
        if row["label"] is not None:
            item["label"] = row["label"]
        edges.setdefault(row["from_slug"], []).append(item)
    _write_json(locations_dir / "edges.json", edges)


def _load_world_files():
    from matrixapi.core.config import get_settings
    from matrixapi.services.world import load_world

    settings = get_settings()
    settings.ensure_dirs()
    return load_world(settings.locations_dir)


def upgrade() -> None:
    connection = op.get_bind()
    _export_locations(connection)

    # accounts: current_location_id -> current_location_slug
    op.add_column("accounts", sa.Column("current_location_slug", sa.String(length=64)))
    op.execute(
        "UPDATE accounts SET current_location_slug = ("
        " SELECT slug FROM locations WHERE locations.id = accounts.current_location_id"
        ")"
    )
    with op.batch_alter_table("accounts") as batch_op:
        batch_op.drop_column("current_location_id")

    # messages: location_id -> location_slug
    op.add_column("messages", sa.Column("location_slug", sa.String(length=64)))
    op.execute(
        "UPDATE messages SET location_slug = ("
        " SELECT slug FROM locations WHERE locations.id = messages.location_id"
        ")"
    )
    with op.batch_alter_table("messages") as batch_op:
        batch_op.drop_index("ix_messages_location_id_id")
        batch_op.drop_column("location_id")
        batch_op.alter_column(
            "location_slug", existing_type=sa.String(length=64), nullable=False
        )
        batch_op.create_index(
            "ix_messages_location_slug_id", ["location_slug", "id"], unique=False
        )

    op.drop_table("location_edges")
    op.drop_table("locations")


def downgrade() -> None:
    world = _load_world_files()
    connection = op.get_bind()

    op.create_table(
        "locations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("icon", sa.String(length=255), nullable=True),
        sa.Column("gradient_from", sa.String(length=7), nullable=False),
        sa.Column("gradient_to", sa.String(length=7), nullable=False),
        sa.Column("accent_color", sa.String(length=7), nullable=False),
        sa.Column("text_color", sa.String(length=7), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )
    ids: dict[str, int] = {}
    for location in world.locations.values():
        connection.execute(
            sa.text(
                "INSERT INTO locations (slug, name, icon, gradient_from,"
                " gradient_to, accent_color, text_color)"
                " VALUES (:slug, :name, :icon, :gradient_from, :gradient_to,"
                " :accent_color, :text_color)"
            ),
            {
                "slug": location.slug,
                "name": location.name,
                "icon": location.icon,
                "gradient_from": location.gradient_from,
                "gradient_to": location.gradient_to,
                "accent_color": location.accent_color,
                "text_color": location.text_color,
            },
        )
        ids[location.slug] = int(
            connection.execute(
                sa.text("SELECT id FROM locations WHERE slug = :slug"),
                {"slug": location.slug},
            ).scalar_one()
        )

    op.create_table(
        "location_edges",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("from_id", sa.Integer(), nullable=False),
        sa.Column("to_id", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=64), nullable=True),
        sa.ForeignKeyConstraint(["from_id"], ["locations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["to_id"], ["locations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("from_id", "to_id", name="uq_location_edges_pair"),
    )
    with op.batch_alter_table("location_edges") as batch_op:
        batch_op.create_index("ix_location_edges_from_id", ["from_id"], unique=False)
    for from_slug, exits in world.edges.items():
        for edge in exits:
            connection.execute(
                sa.text(
                    "INSERT INTO location_edges (from_id, to_id, label)"
                    " VALUES (:from_id, :to_id, :label)"
                ),
                {
                    "from_id": ids[from_slug],
                    "to_id": ids[edge.to],
                    "label": edge.label,
                },
            )

    op.add_column("accounts", sa.Column("current_location_id", sa.Integer()))
    op.execute(
        "UPDATE accounts SET current_location_id = ("
        " SELECT id FROM locations WHERE locations.slug = accounts.current_location_slug"
        ")"
    )
    with op.batch_alter_table("accounts") as batch_op:
        batch_op.drop_column("current_location_slug")

    op.add_column("messages", sa.Column("location_id", sa.Integer()))
    op.execute(
        "UPDATE messages SET location_id = ("
        " SELECT id FROM locations WHERE locations.slug = messages.location_slug"
        ")"
    )
    with op.batch_alter_table("messages") as batch_op:
        batch_op.drop_index("ix_messages_location_slug_id")
        batch_op.drop_column("location_slug")
        batch_op.alter_column("location_id", existing_type=sa.Integer(), nullable=False)
        batch_op.create_index(
            "ix_messages_location_id_id", ["location_id", "id"], unique=False
        )
