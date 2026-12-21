"""ORM-модели MatrixAPI.

Одна таблица `accounts` с дискриминатором `kind` — люди и боты живут
в одном графе и в одном потоке сообщений. Локации хранятся в файлах,
поэтому ссылки на них — slug-строки.
"""

import re
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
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
    current_location_slug: Mapped[str | None] = mapped_column(String(64))
    password_hash: Mapped[str | None] = mapped_column(String(255))
    developer_id: Mapped[int | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE")
    )
    token_hash: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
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


class Message(Base):
    """Сообщение в локации (локация — slug из файлового мира)."""

    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('say', 'emote', 'system', 'comment')",
            name="ck_messages_kind",
        ),
        Index("ix_messages_location_slug_id", "location_slug", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    location_slug: Mapped[str] = mapped_column(String(64), nullable=False)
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


class LocationTurn(Base):
    """Сохранённое состояние очерёдности ходов в одной локации.

    Хранится в БД для диагностики и согласованности записей, но при старте
    сервера не восстанавливается: в очереди должны быть только онлайн-игроки.
    Дедлайн — стенное UTC-время, а не монотонные часы процесса.
    """

    __tablename__ = "location_turns"
    __table_args__ = (Index("ix_location_turns_deadline", "deadline"),)

    location_slug: Mapped[str] = mapped_column(String(64), primary_key=True)
    order: Mapped[list[int]] = mapped_column(JSON, nullable=False, default=list)
    index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    deadline: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    skipped: Mapped[list[int]] = mapped_column(JSON, nullable=False, default=list)
    generation: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
