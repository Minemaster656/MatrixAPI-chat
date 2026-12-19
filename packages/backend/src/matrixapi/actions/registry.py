"""Реестр действий и их запуск из WebSocket-обработчиков."""

from matrixapi.actions.base import Action, ActionContext
from matrixapi.actions.move import MoveAction
from matrixapi.realtime.connection import Connection
from matrixapi.schemas.ws import error_event

ACTIONS: dict[str, Action] = {}


def register(action: Action) -> None:
    ACTIONS[action.name] = action


register(MoveAction())


async def run_action(connection: Connection, action_name: str, payload: dict) -> None:
    """Выполняет действие от имени connection.account; ошибки шлёт автору."""
    app = connection.websocket.app
    hub = app.state.hub
    action = ACTIONS.get(action_name)
    if action is None:
        await hub.send(
            connection,
            error_event("unknown_action", f"Неизвестное действие: {action_name!r}"),
        )
        return

    async with app.state.session_factory() as session:
        ctx = ActionContext(
            account=connection.account,
            session=session,
            hub=hub,
            turns=app.state.turns,
            world=app.state.world,
            connection=connection,
        )
        result = await action.execute(ctx, payload)

    if not result.ok:
        await hub.send(
            connection,
            error_event(
                result.code or "action_failed",
                result.message or "Действие не выполнено",
            ),
        )
