from dataclasses import dataclass

from fastapi import WebSocket

from matrixapi.db.models import Account


@dataclass(eq=False)
class Connection:
    """Одно активное WebSocket-соединение актора (человека или бота)."""

    websocket: WebSocket
    account: Account
    location_id: int
