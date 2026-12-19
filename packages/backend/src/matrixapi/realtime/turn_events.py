"""Рассылка состояния ходов в комнату локации."""

from matrixapi.realtime.hub import Hub
from matrixapi.realtime.turns import TurnManager
from matrixapi.schemas.ws import turn_event


async def announce_turn(hub: Hub, turns: TurnManager, location: str) -> None:
    snapshot = turns.snapshot(location)
    if snapshot is None:
        return
    await hub.broadcast(location, turn_event(snapshot))
