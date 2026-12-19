"""Hub реалтайма: комнаты по локациям.

In-memory реализация. Интерфейс намеренно узкий — при необходимости
заменяется на Redis pub/sub без правок сервисов.
"""

from collections import defaultdict

from matrixapi.db.models import Account
from matrixapi.realtime.connection import Connection


class Hub:
    def __init__(self) -> None:
        self._rooms: dict[str, set[Connection]] = defaultdict(set)
        self._by_account: dict[str, set[Connection]] = defaultdict(set)

    async def connect(self, connection: Connection) -> None:
        self._rooms[connection.location].add(connection)
        self._by_account[connection.account.id].add(connection)

    async def disconnect(self, connection: Connection) -> None:
        room = self._rooms.get(connection.location)
        if room is not None:
            room.discard(connection)
            if not room:
                del self._rooms[connection.location]
        owned = self._by_account.get(connection.account.id)
        if owned is not None:
            owned.discard(connection)
            if not owned:
                del self._by_account[connection.account.id]

    async def move(self, connection: Connection, location: str) -> None:
        """Переносит соединение в другую комнату (без рассылки событий)."""
        if connection.location == location:
            return
        old_room = self._rooms.get(connection.location)
        if old_room is not None:
            old_room.discard(connection)
            if not old_room:
                del self._rooms[connection.location]
        connection.location = location
        self._rooms[location].add(connection)

    async def close_account(
        self, account_id: int, *, code: int = 4401, reason: str = ""
    ) -> None:
        """Закрывает все соединения аккаунта (например, после перевыпуска токена)."""
        for connection in list(self._by_account.get(account_id, ())):
            try:
                await connection.websocket.close(code=code, reason=reason)
            except Exception:
                pass

    def occupants(self, location: str) -> list[Account]:
        """Уникальные аккаунты, которые сейчас онлайн в локации."""
        unique: dict[int, Account] = {}
        for connection in self._rooms.get(location, ()):
            unique.setdefault(connection.account.id, connection.account)
        return list(unique.values())

    async def send(self, connection: Connection, event: dict) -> bool:
        try:
            await connection.websocket.send_json(event)
            return True
        except Exception:
            # Соединение умерло — receive-цикл владельца сам вызовет disconnect.
            return False

    async def broadcast(
        self,
        location: str,
        event: dict,
        *,
        exclude: Connection | None = None,
    ) -> None:
        for connection in list(self._rooms.get(location, ())):
            if connection is exclude:
                continue
            await self.send(connection, event)
