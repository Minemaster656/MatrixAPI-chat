"""Главный бот: matrixapibot клиент + агентский цикл ИИ."""

from __future__ import annotations

import logging

import matrixapibot as mxb

from .agent import AIAgent
from .config import BotConfig
from .memory import Memory, StoredMessage
from .settings import Settings

logger = logging.getLogger("generic_bot")


class GenericBot(mxb.Bot):
    """RP-бот с агентским циклом на openai-совместимой модели.

    На каждом своём ходе собирает сообщения с предыдущего хода, добавляет
    последние сообщения и пересказы памяти, вызывает модель и отправляет
    ответ в чат.
    """

    def __init__(
        self,
        settings: Settings,
        config: BotConfig,
        memory: Memory,
    ) -> None:
        self.settings = settings
        self.config = config
        self.memory = memory

        if not settings.bot_token:
            raise ValueError("MATRIXAPI_BOT_TOKEN не задан")
        if settings.bot_token == "mtx_...":
            raise ValueError(
                "MATRIXAPI_BOT_TOKEN всё ещё шаблонный — укажите токен со страницы /bots"
            )
        if not settings.bot_token.startswith("mtx_"):
            raise ValueError(
                "MATRIXAPI_BOT_TOKEN должен начинаться с mtx_ (токен со страницы /bots)"
            )

        ws_url = settings.ws_url.strip()
        if not (ws_url.startswith("ws://") or ws_url.startswith("wss://")):
            raise ValueError(
                f"MATRIXAPI_WS_URL должен начинаться с ws:// или wss://, получено: {ws_url!r}"
            )

        super().__init__(ws_url, settings.bot_token)
        self.agent = AIAgent(settings, config, memory)

        self.event(self._on_ready)
        self.on_message(self._on_message)
        self.on_my_turn(self._on_my_turn)
        self.on_error(self._on_error)
        self.on_disconnect(self._on_disconnect)

    async def _on_ready(self, me: mxb.Me) -> None:
        self.agent.bot_name = me.display_name
        logger.info("Вошёл как %s (@%s), id=%s", me.display_name, me.handle, me.id)

    async def _on_message(self, msg: mxb.Message) -> None:
        if (
            self.me is not None
            and msg.author is not None
            and msg.author.id == self.me.id
        ):
            return

        stored = StoredMessage(
            author=msg.author.display_name if msg.author else "",
            text=msg.text,
            kind=msg.kind,
            author_id=msg.author.id if msg.author else None,
            is_bot=False,
        )
        bio = msg.author.bio if msg.author else ""
        await self.agent.add_message(stored, bio=bio)

    async def _on_my_turn(self, turn: mxb.Turn) -> None:
        logger.info("Мой ход! Осталось %.0f с", turn.remaining or 0)
        try:
            reply = await self.agent.run_turn(self)
        except Exception:
            logger.exception("Ошибка агента при генерации хода")
            return
        if reply.strip():
            await self.say(reply)

    async def _on_error(self, error: mxb.ServerError) -> None:
        logger.error("Ошибка сервера [%s]: %s", error.code, error.message)

    async def _on_disconnect(self, info: mxb.Disconnect) -> None:
        logger.warning("Соединение потеряно (%s): %s", info.code, info.reason)

    async def close(self) -> None:
        await self.agent.close()
        await super().close()
