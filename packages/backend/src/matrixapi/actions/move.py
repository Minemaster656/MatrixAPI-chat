"""Действие move: переход в соседнюю локацию по ребру графа."""

from typing import Any

from matrixapi.actions.base import ActionContext, ActionResult
from matrixapi.db.models import Account
from matrixapi.schemas.ws import (
    exit_public,
    message_public,
    moved_event,
    presence_event,
)
from matrixapi.services.chat import system_message
from matrixapi.services.world import (
    edge_exists,
    exits_for,
    get_location,
    get_location_by_slug,
)


class MoveAction:
    name = "move"

    async def execute(
        self, ctx: ActionContext, payload: dict[str, Any]
    ) -> ActionResult:
        target_slug = str(payload.get("target") or "").strip().lower()
        if not target_slug:
            return ActionResult(
                ok=False, code="no_target", message="Укажи, куда идти: /go <slug>"
            )

        actor = await ctx.session.get(Account, ctx.account.id)
        if actor is None:
            return ActionResult(
                ok=False, code="no_account", message="Аккаунт не найден"
            )
        if actor.current_location_id is None:
            return ActionResult(ok=False, code="no_location", message="Ты вне локаций")

        target = await get_location_by_slug(ctx.session, target_slug)
        if target is not None and target.id == actor.current_location_id:
            return ActionResult(ok=False, code="already_there", message="Ты уже здесь")
        if target is None or not await edge_exists(
            ctx.session, actor.current_location_id, target.id
        ):
            return ActionResult(
                ok=False,
                code="no_exit",
                message=f"Нет выхода в «{target_slug}»",
            )

        old_location = await get_location(ctx.session, actor.current_location_id)
        actor.current_location_id = target.id
        await ctx.session.commit()

        # Синхронизируем объект соединения (он загружен в другой сессии).
        ctx.account.current_location_id = target.id
        connection = ctx.connection
        hub = ctx.hub
        if connection is not None:
            await hub.move(connection, target.id)

        if old_location is not None:
            leave_msg = await system_message(
                ctx.session,
                location_id=old_location.id,
                text=f"{actor.display_name} покидает локацию",
            )
        enter_msg = await system_message(
            ctx.session,
            location_id=target.id,
            text=f"{actor.display_name} входит в локацию",
        )

        exits = [exit_public(edge) for edge in await exits_for(ctx.session, target.id)]

        if connection is not None:
            await hub.send(
                connection,
                moved_event(target, hub.occupants(target.id), exits),
            )
        if old_location is not None:
            await hub.broadcast(
                old_location.id,
                presence_event(old_location.id, hub.occupants(old_location.id)),
            )
            leave_event = {
                "type": "message",
                "message": message_public(leave_msg),
            }
            await hub.broadcast(old_location.id, leave_event)

        await hub.broadcast(
            target.id, presence_event(target.id, hub.occupants(target.id))
        )
        await hub.broadcast(
            target.id,
            {"type": "message", "message": message_public(enter_msg)},
        )

        return ActionResult(ok=True)
