"""Сериализация сущностей в конверты WebSocket-протокола."""

from datetime import datetime, timezone
from typing import Any

from matrixapi.db.models import Account, Location, LocationEdge, Message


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
        "avatar_url": account.avatar_url,
        "accent_color": account.accent_color,
    }


def location_public(location: Location) -> dict[str, Any]:
    return {
        "id": location.id,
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
        "location_id": message.location_id,
        "kind": message.kind,
        "text": message.text,
        "created_at": iso_utc(message.created_at),
        "author": account_public(message.author)
        if message.author is not None
        else None,
    }


def exit_public(edge: LocationEdge) -> dict[str, Any]:
    target = edge.to_location
    return {
        "slug": target.slug,
        "name": target.name,
        "icon": target.icon,
        "label": edge.label,
    }


def hello_event(
    account: Account,
    location: Location,
    occupants: list[Account],
    exits: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "type": "hello",
        "self": account_public(account),
        "location": location_public(location),
        "occupants": [account_public(item) for item in occupants],
        "exits": exits,
    }


def presence_event(location_id: int, occupants: list[Account]) -> dict[str, Any]:
    return {
        "type": "presence",
        "location_id": location_id,
        "occupants": [account_public(item) for item in occupants],
    }


def moved_event(
    location: Location,
    occupants: list[Account],
    exits: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "type": "moved",
        "location": location_public(location),
        "occupants": [account_public(item) for item in occupants],
        "exits": exits,
    }


def notice_event(text: str) -> dict[str, Any]:
    return {"type": "notice", "text": text}


def error_event(code: str, message: str) -> dict[str, Any]:
    return {"type": "error", "code": code, "message": message}
