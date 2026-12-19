"""Сериализация сущностей в конверты WebSocket-протокола."""

from datetime import datetime, timedelta, timezone
from typing import Any

from matrixapi.db.models import Account, Message
from matrixapi.realtime.turns import TurnSnapshot
from matrixapi.services.world import Exit, Location, World


def iso_utc(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def account_public(account: Account) -> dict[str, Any]:
    return {
        "id": account.id,
        "kind": account.kind,
        "handle": account.handle,
        "display_name": account.display_name,
        "bio": account.bio,
        "avatar_url": account.avatar_url,
        "accent_color": account.accent_color,
    }


def location_public(location: Location) -> dict[str, Any]:
    return {
        "slug": location.slug,
        "name": location.name,
        "icon": location.icon,
        "gradient_from": location.gradient_from,
        "gradient_to": location.gradient_to,
        "accent_color": location.accent_color,
        "text_color": location.text_color,
    }


def message_public(message: Message) -> dict[str, Any]:
    return {
        "id": message.id,
        "location": message.location_slug,
        "kind": message.kind,
        "text": message.text,
        "created_at": iso_utc(message.created_at),
        "author": account_public(message.author)
        if message.author is not None
        else None,
    }


def exit_public(world: World, edge: Exit) -> dict[str, Any]:
    target = world.get(edge.to)
    return {
        "slug": edge.to,
        "name": target.name if target is not None else edge.to,
        "icon": target.icon if target is not None else None,
        "label": edge.label,
    }


def hello_event(
    account: Account,
    location: Location,
    occupants: list[Account],
    exits: list[dict[str, Any]],
    turn: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "type": "hello",
        "self": account_public(account),
        "location": location_public(location),
        "occupants": [account_public(item) for item in occupants],
        "exits": exits,
    }
    if turn is not None:
        payload["turn"] = turn
    return payload


def presence_event(location: str, occupants: list[Account]) -> dict[str, Any]:
    return {
        "type": "presence",
        "location": location,
        "occupants": [account_public(item) for item in occupants],
    }


def moved_event(
    location: Location,
    occupants: list[Account],
    exits: list[dict[str, Any]],
    turn: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "type": "moved",
        "location": location_public(location),
        "occupants": [account_public(item) for item in occupants],
        "exits": exits,
    }
    if turn is not None:
        payload["turn"] = turn
    return payload


def turn_public(snapshot: TurnSnapshot) -> dict[str, Any]:
    deadline = None
    if snapshot.remaining is not None:
        deadline = iso_utc(
            datetime.now(timezone.utc) + timedelta(seconds=snapshot.remaining)
        )
    return {
        "location": snapshot.location,
        "order": [account_public(item) for item in snapshot.order],
        "current": account_public(snapshot.current)
        if snapshot.current is not None
        else None,
        "free": snapshot.free,
        "deadline": deadline,
        "remaining": round(snapshot.remaining, 3)
        if snapshot.remaining is not None
        else None,
    }


def turn_event(snapshot: TurnSnapshot) -> dict[str, Any]:
    return {"type": "turn", "turn": turn_public(snapshot)}


def notice_event(text: str) -> dict[str, Any]:
    return {"type": "notice", "text": text}


def error_event(code: str, message: str) -> dict[str, Any]:
    return {"type": "error", "code": code, "message": message}
