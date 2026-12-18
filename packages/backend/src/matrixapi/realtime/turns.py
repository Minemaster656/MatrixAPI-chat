"""Очередность ходов в локации (in-memory, живёт вместе с WS-комнатой).

Правила:

- у каждой локации свой список аккаунтов; новый участник — в конец;
- говорить реплики/эмоуты может только текущий, остальным — ``not_your_turn``;
- после реплики ход переходит следующему;
- если текущий не успел за ``timeout`` секунд, ход переходит дальше;
- если пропустили полный круг, включается «свободный ход»: начать может любой;
  первая реплика снова запускает обычную очередь.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from matrixapi.db.models import Account


@dataclass
class TurnState:
    order: list[Account] = field(default_factory=list)
    index: int | None = None
    deadline: float | None = None
    skipped: set[int] = field(default_factory=set)
    generation: int = 0


@dataclass(frozen=True)
class TurnSnapshot:
    location_id: int
    order: tuple[Account, ...]
    current: Account | None
    free: bool
    deadline: float | None
    remaining: float | None


class TurnManager:
    def __init__(self, timeout: float = 300.0) -> None:
        self.timeout = timeout
        self.on_expire: Callable[[int], Awaitable[None]] | None = None
        self._states: dict[int, TurnState] = {}
        self._timers: dict[int, asyncio.Task[None]] = {}

    @staticmethod
    def _now() -> float:
        return time.monotonic()

    def _cancel_timer(self, location_id: int) -> None:
        task = self._timers.pop(location_id, None)
        if task is not None and task is not asyncio.current_task():
            task.cancel()

    def _schedule(self, location_id: int, state: TurnState) -> None:
        self._cancel_timer(location_id)
        if state.index is None or state.deadline is None:
            return
        state.generation += 1
        generation = state.generation
        delay = max(0.0, state.deadline - self._now())
        self._timers[location_id] = asyncio.create_task(
            self._timer(location_id, generation, delay),
            name=f"matrixapi-turn-{location_id}",
        )

    async def _timer(self, location_id: int, generation: int, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            return
        await self._expire(location_id, generation)

    async def _expire(self, location_id: int, generation: int) -> None:
        state = self._states.get(location_id)
        if state is None or state.generation != generation or state.index is None:
            return
        if state.deadline is not None and self._now() < state.deadline:
            self._schedule(location_id, state)
            return
        self.skip_current(location_id)
        await self._notify(location_id)

    async def _notify(self, location_id: int) -> None:
        if self.on_expire is not None:
            await self.on_expire(location_id)

    async def refresh(self, location_id: int) -> bool:
        """Проверяет дедлайн вручную (на случай гонки с таймером)."""
        state = self._states.get(location_id)
        if (
            state is None
            or state.index is None
            or state.deadline is None
            or self._now() < state.deadline
        ):
            return False
        self.skip_current(location_id)
        await self._notify(location_id)
        return True

    # --- очередь ---

    async def close(self) -> None:
        """Останавливает все таймеры и очищает состояние (при shutdown)."""
        tasks = list(self._timers.values())
        self._timers.clear()
        self._states.clear()
        for task in tasks:
            task.cancel()
        for task in tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass

    def join(self, location_id: int, account: Account) -> bool:
        state = self._states.get(location_id)
        if state is None:
            state = TurnState(order=[account])
            self._states[location_id] = state
            state.index = 0
            state.deadline = self._now() + self.timeout
            self._schedule(location_id, state)
            return True
        if any(item.id == account.id for item in state.order):
            return False
        state.order.append(account)
        return True

    def leave(self, location_id: int, account_id: int) -> bool:
        state = self._states.get(location_id)
        if state is None:
            return False
        index = next(
            (i for i, item in enumerate(state.order) if item.id == account_id), None
        )
        if index is None:
            return False

        was_current = state.index == index
        state.order.pop(index)
        state.skipped.discard(account_id)

        if not state.order:
            self._states.pop(location_id, None)
            self._cancel_timer(location_id)
            return True

        if state.index is None:
            return True
        if index < state.index:
            state.index -= 1
        elif was_current:
            if state.index >= len(state.order):
                state.index = 0
            state.deadline = self._now() + self.timeout
            self._schedule(location_id, state)
        return True

    def consume(self, location_id: int, account_id: int) -> bool:
        """Фиксирует реплику: если ход был у аккаунта, передаёт следующему."""
        state = self._states.get(location_id)
        if state is None or not state.order:
            return False
        index = next(
            (i for i, item in enumerate(state.order) if item.id == account_id), None
        )
        if index is None:
            return False
        if state.index is not None and state.order[state.index].id != account_id:
            return False

        state.skipped.clear()
        if state.index is None:
            state.index = index
        state.index = (state.index + 1) % len(state.order)
        state.deadline = self._now() + self.timeout
        self._schedule(location_id, state)
        return True

    def skip_current(self, location_id: int) -> bool:
        """Пропускает текущего; после полного круга включает свободный ход."""
        state = self._states.get(location_id)
        if state is None or state.index is None or not state.order:
            return False
        state.skipped.add(state.order[state.index].id)
        if len(state.skipped) >= len(state.order):
            state.index = None
            state.deadline = None
            state.skipped.clear()
            self._cancel_timer(location_id)
            return True
        state.index = (state.index + 1) % len(state.order)
        state.deadline = self._now() + self.timeout
        self._schedule(location_id, state)
        return True

    def allowed(self, location_id: int, account_id: int) -> bool:
        state = self._states.get(location_id)
        if state is None or not state.order or state.index is None:
            return True
        return state.order[state.index].id == account_id

    def snapshot(self, location_id: int) -> TurnSnapshot | None:
        state = self._states.get(location_id)
        if state is None or not state.order:
            return None
        current = state.order[state.index] if state.index is not None else None
        remaining = (
            max(0.0, state.deadline - self._now())
            if state.deadline is not None
            else None
        )
        return TurnSnapshot(
            location_id=location_id,
            order=tuple(state.order),
            current=current,
            free=state.index is None,
            deadline=state.deadline,
            remaining=remaining,
        )
