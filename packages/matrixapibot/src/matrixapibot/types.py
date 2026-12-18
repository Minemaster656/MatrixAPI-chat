"""Типы данных MatrixAPI-бота: аккаунты, локации, сообщения, события."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .bot import Bot


def parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


@dataclass(frozen=True)
class Account:
    id: int
    kind: str
    handle: str
    display_name: str
    avatar_url: str | None = None
    accent_color: str = "#533483"

    @classmethod
    def from_public(cls, data: dict[str, Any]) -> Account:
        return cls(
            id=int(data.get("id", 0)),
            kind=str(data.get("kind", "human")),
            handle=str(data.get("handle", "")),
            display_name=str(data.get("display_name", "")),
            avatar_url=data.get("avatar_url"),
            accent_color=str(data.get("accent_color", "#533483")),
        )


# Аккаунт самого бота в on_ready.
Me = Account


@dataclass(frozen=True)
class Location:
    id: int
    slug: str
    name: str
    icon: str | None = None
    gradient_from: str = "#2771b6"
    gradient_to: str = "#8246a8"
    accent_color: str = "#533483"
    text_color: str = "#ffffff"

    @classmethod
    def from_public(cls, data: dict[str, Any]) -> Location:
        return cls(
            id=int(data.get("id", 0)),
            slug=str(data.get("slug", "")),
            name=str(data.get("name", "")),
            icon=data.get("icon"),
            gradient_from=str(data.get("gradient_from", "#2771b6")),
            gradient_to=str(data.get("gradient_to", "#8246a8")),
            accent_color=str(data.get("accent_color", "#533483")),
            text_color=str(data.get("text_color", "#ffffff")),
        )


@dataclass(frozen=True)
class Exit:
    slug: str
    name: str
    icon: str | None = None
    label: str | None = None

    @classmethod
    def from_public(cls, data: dict[str, Any]) -> Exit:
        return cls(
            slug=str(data.get("slug", "")),
            name=str(data.get("name", "")),
            icon=data.get("icon"),
            label=data.get("label"),
        )


@dataclass(frozen=True)
class Room:
    """Снимок текущей комнаты: локация, обитатели, выходы."""

    location: Location
    occupants: tuple[Account, ...] = ()
    exits: tuple[Exit, ...] = ()


@dataclass(frozen=True)
class Turn:
    """Состояние очерёдности ходов в локации."""

    location_id: int
    order: tuple[Account, ...] = ()
    current: Account | None = None
    free: bool = False
    deadline: datetime | None = None
    remaining: float | None = None
    is_mine: bool = False


@dataclass(frozen=True)
class Message:
    id: int
    location_id: int
    kind: str
    text: str
    created_at: datetime | None = None
    author: Account | None = None
    bot: Bot | None = field(default=None, repr=False, compare=False)

    @property
    def reply_to(self) -> Account | None:
        """Автор сообщения — если нужно ответить адресно."""
        return self.author

    async def send(self, text: str) -> None:
        assert self.bot is not None, "Сообщение не привязано к боту"
        await self.bot.say(text)

    async def emote(self, text: str) -> None:
        assert self.bot is not None, "Сообщение не привязано к боту"
        await self.bot.emote(text)

    async def comment(self, text: str) -> None:
        assert self.bot is not None, "Сообщение не привязано к боту"
        await self.bot.comment(text)

    async def move(self, slug: str) -> None:
        assert self.bot is not None, "Сообщение не привязано к боту"
        await self.bot.move(slug)


@dataclass(frozen=True)
class Presence:
    location_id: int
    occupants: tuple[Account, ...] = ()


@dataclass(frozen=True)
class Moved:
    location: Location
    occupants: tuple[Account, ...] = ()
    exits: tuple[Exit, ...] = ()


@dataclass(frozen=True)
class Notice:
    """Эфемерный ответ сервера только боту (справка, список выходов)."""

    text: str


@dataclass(frozen=True)
class ServerError:
    code: str
    message: str


@dataclass(frozen=True)
class Disconnect:
    code: int | None
    reason: str
