"""ORM-модели MatrixAPI.

Одна таблица `accounts` с дискриминатором `kind` — люди и боты живут
в одном графе и в одном потоке сообщений.
"""

import re
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from matrixapi.db.base import Base

HEX_COLOR_RE = re.compile(r"^#[0-9a-f]{6}$")


class HexColor(TypeDecorator[str]):
    """Цвет строго в формате `#rrggbb`, в нижнем регистре."""

    impl = String(7)
    cache_ok = True

    def process_bind_param(self, value: str | None, dialect) -> str | None:
        if value is None:
            return None
        value = str(value).strip().lower()
        if not HEX_COLOR_RE.match(value):
            raise ValueError(f"Ожидался цвет #rrggbb, получено: {value!r}")
        return value

    def process_result_value(self, value: str | None, dialect) -> str | None:
        return value


class Account(Base):
    """Аккаунт человека или бота."""

    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint("kind IN ('human', 'bot')", name="ck_accounts_kind"),
        CheckConstraint(
            "(kind = 'human' AND password_hash IS NOT NULL"
            " AND developer_id IS NULL AND token_hash IS NULL)"
            " OR (kind = 'bot' AND password_hash IS NULL"
            " AND developer_id IS NOT NULL AND token_hash IS NOT NULL)",
            name="ck_accounts_kind_fields",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    handle: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    avatar_path: Mapped[str | None] = mapped_column(String(255))
    bio: Mapped[str] = mapped_column(Text, nullable=False, default="")
    accent_color: Mapped[str] = mapped_column(
        HexColor, nullable=False, default="#533483"
    )
    current_location_id: Mapped[int | None] = mapped_column(
        ForeignKey("locations.id", ondelete="SET NULL")
    )
    password_hash: Mapped[str | None] = mapped_column(String(255))
    developer_id: Mapped[int | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE")
    )
    token_hash: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    current_location: Mapped["Location | None"] = relationship(
        foreign_keys=[current_location_id], lazy="selectin"
    )
    developer: Mapped["Account | None"] = relationship(
        remote_side="Account.id",
        foreign_keys=[developer_id],
        back_populates="bots",
        lazy="selectin",
    )
    bots: Mapped[list["Account"]] = relationship(
        back_populates="developer",
        foreign_keys=[developer_id],
        lazy="raise",
    )

    @property
    def is_bot(self) -> bool:
        return self.kind == "bot"

    @property
    def avatar_url(self) -> str | None:
        if not self.avatar_path:
            return None
        return f"/avatars/{self.avatar_path}"


class Location(Base):
    """Локация мира. Визуальные параметры — прямо в модели."""

    __tablename__ = "locations"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    icon: Mapped[str | None] = mapped_column(String(255))
    gradient_from: Mapped[str] = mapped_column(HexColor, nullable=False)
    gradient_to: Mapped[str] = mapped_column(HexColor, nullable=False)
    accent_color: Mapped[str] = mapped_column(
        HexColor, nullable=False, default="#533483"
    )
    text_color: Mapped[str] = mapped_column(HexColor, nullable=False, default="#ffffff")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class LocationEdge(Base):
    """Направленное ребро графа локаций.

    Двусторонние связи на входе API превращаются в две строки — в БД
    лежат только направленные рёбра, рантайм-запросы простые.
    """

    __tablename__ = "location_edges"
    __table_args__ = (
        UniqueConstraint("from_id", "to_id", name="uq_location_edges_pair"),
        Index("ix_location_edges_from_id", "from_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    from_id: Mapped[int] = mapped_column(
        ForeignKey("locations.id", ondelete="CASCADE"), nullable=False
    )
    to_id: Mapped[int] = mapped_column(
        ForeignKey("locations.id", ondelete="CASCADE"), nullable=False
    )
    label: Mapped[str | None] = mapped_column(String(64))

    from_location: Mapped["Location"] = relationship(
        foreign_keys=[from_id], lazy="selectin"
    )
    to_location: Mapped["Location"] = relationship(
        foreign_keys=[to_id], lazy="selectin"
    )


class Message(Base):
    """Сообщение в локации."""

    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('say', 'emote', 'system', 'comment')",
            name="ck_messages_kind",
        ),
        Index("ix_messages_location_id_id", "location_id", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    location_id: Mapped[int] = mapped_column(
        ForeignKey("locations.id", ondelete="CASCADE"), nullable=False
    )
    author_id: Mapped[int | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    author: Mapped["Account | None"] = relationship(
        foreign_keys=[author_id], lazy="selectin"
    )
    location: Mapped["Location"] = relationship(lazy="raise")
