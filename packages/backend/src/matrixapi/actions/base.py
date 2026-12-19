"""Действия (actions): выполняются бэкендом по интенту или envelope action."""

from dataclasses import dataclass, field
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from matrixapi.db.models import Account
from matrixapi.realtime.connection import Connection
from matrixapi.realtime.hub import Hub
from matrixapi.realtime.turns import TurnManager
from matrixapi.services.world import World


@dataclass
class ActionContext:
    account: Account
    session: AsyncSession
    hub: Hub
    turns: TurnManager
    world: World
    connection: Connection | None = None


@dataclass
class ActionResult:
    ok: bool
    code: str = ""
    message: str = ""
    data: dict[str, Any] = field(default_factory=dict)


class Action(Protocol):
    name: str

    async def execute(
        self, ctx: ActionContext, payload: dict[str, Any]
    ) -> ActionResult: ...
