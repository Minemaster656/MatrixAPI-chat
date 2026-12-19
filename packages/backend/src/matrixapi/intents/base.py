"""Интенты: разбор пользовательского ввода в действия или эфемерные ответы.

Резолвер не трогает БД на запись и не рассылает события — только читает
контекст и возвращает Intent (выполнить действие) либо Reply (ответить
только автору) либо None (это обычное сообщение чата).
"""

from dataclasses import dataclass, field
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from matrixapi.db.models import Account
from matrixapi.services.world import World


@dataclass(frozen=True)
class Intent:
    action: str
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Reply:
    """Эфемерный ответ только автору (в историю не сохраняется)."""

    text: str


@dataclass
class IntentContext:
    session: AsyncSession
    account: Account
    world: World


Resolution = Intent | Reply | None


class Resolver(Protocol):
    async def resolve(self, text: str, ctx: IntentContext) -> Resolution: ...
