"""Действие move: переход в соседнюю локацию по ребру графа."""

from typing import Any

from matrixapi.actions.base import ActionContext, ActionResult
from matrixapi.db.models import Account
from matrixapi.realtime.turn_events import announce_turn
from matrixapi.schemas.ws import (
    exit_public,
    message_public,
    moved_event,
    presence_event,
    turn_public,
)
from matrixapi.services.chat import system_message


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
        old_slug = actor.current_location_slug
        world = ctx.world
        if old_slug is None or world.get(old_slug) is None:
            return ActionResult(ok=False, code="no_location", message="Ты вне локаций")

        target = world.get(target_slug)
        if target is not None and target.slug == old_slug:
            return ActionResult(ok=False, code="already_there", message="Ты уже здесь")
        if target is None or not world.edge_exists(old_slug, target.slug):
            return ActionResult(
                ok=False,
                code="no_exit",
                message=f"Нет выхода в «{target_slug}»",
            )

        old_location = world.get(old_slug)
        actor.current_location_slug = target.slug
        await ctx.session.commit()

        # Синхронизируем объект соединения (он загружен в другой сессии).
        ctx.account.current_location_slug = target.slug
        connection = ctx.connection
        hub = ctx.hub
        turns = ctx.turns
        if connection is not None:
            await hub.move(connection, target.slug)
            if not any(occupant.id == actor.id for occupant in hub.occupants(old_slug)):
                turns.leave(old_slug, actor.id)
            turns.join(target.slug, actor)

        new_turn = turns.snapshot(target.slug)
        turn_payload = turn_public(new_turn) if new_turn is not None else None

        if old_location is not None:
            leave_msg = await system_message(
                ctx.session,
                location=old_slug,
                text=f"{actor.display_name} покидает локацию",
            )
        enter_msg = await system_message(
            ctx.session,
            location=target.slug,
            text=f"{actor.display_name} входит в локацию",
        )

        exits = [exit_public(world, edge) for edge in world.exits(target.slug)]

        if connection is not None:
            await hub.send(
                connection,
                moved_event(
                    target,
                    hub.occupants(target.slug),
                    exits,
                    turn=turn_payload,
                ),
            )
        if old_location is not None:
            await hub.broadcast(
                old_slug,
                presence_event(old_slug, hub.occupants(old_slug)),
            )
            await announce_turn(hub, turns, old_slug)
            leave_event = {
                "type": "message",
                "message": message_public(leave_msg),
            }
            await hub.broadcast(old_slug, leave_event)

        await hub.broadcast(
            target.slug, presence_event(target.slug, hub.occupants(target.slug))
        )
        await announce_turn(hub, turns, target.slug)
        await hub.broadcast(
            target.slug,
            {"type": "message", "message": message_public(enter_msg)},
        )

        return ActionResult(ok=True)
