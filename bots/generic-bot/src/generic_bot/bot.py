"""Главный бот: matrixapibot клиент + агентский цикл ИИ."""

from __future__ import annotations

import logging

import matrixapibot as mxb

from .agent import AIAgent
from .settings import Settings

logger = logging.getLogger("generic_bot")


class GenericBot(mxb.Bot):
    """RP-бот с агентским циклом на openai-совместимой модели (llama.cpp и др.).

    При каждом своём ходе собирает сообщения с последнего своего хода, вызывает
    модель и отправляет ответ в чат.
    """

    SYSTEM_PROMPT = (
        "Ты персонаж в текстовом ролевом чате MatrixAPI. "
        "Отвечай от первого лица, кратко и по существу, без markdown. "
        "Говори только когда пришёл твой ход."
    )

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or Settings()
        if not self.settings.bot_token:
            raise ValueError("MATRIXAPI_BOT_TOKEN не задан")
        if not self.settings.bot_token.startswith("mtx_"):
            raise ValueError(
                "MATRIXAPI_BOT_TOKEN должен начинаться с mtx_ (токен со страницы /bots)"
            )
        super().__init__(self.settings.ws_url, self.settings.bot_token)
        self.agent = AIAgent(self.settings)
        self.greeted = False

        self.event(self._on_ready)
        self.on_message(self._on_message)
        self.on_my_turn(self._on_my_turn)
        self.on_error(self._on_error)
        self.on_disconnect(self._on_disconnect)

    async def _on_ready(self, me: mxb.Me) -> None:
        logger.info("Вошёл как %s (@%s), id=%s", me.display_name, me.handle, me.id)

    async def _on_message(self, msg: mxb.Message) -> None:
        if self.me is not None and msg.author is not None and msg.author.id == self.me.id:
            return
        self.agent.add_message(
            author=msg.author.handle if msg.author else "неизвестно",
            text=msg.text,
            kind=msg.kind,
            is_bot=False,
        )

    async def _on_my_turn(self, turn: mxb.Turn) -> None:
        logger.info("Мой ход! Осталось %.0f с", turn.remaining or 0)
        if not self.greeted:
            self.greeted = True
            await self.say("привет. *осматривается*")
            return
        try:
            reply = await self.agent.run_turn(self.SYSTEM_PROMPT)
            if reply.strip():
                await self.say(reply)
        except Exception:
            logger.exception("Ошибка агента при генерации хода")

    async def _on_error(self, error: mxb.ServerError) -> None:
        logger.error("Ошибка сервера [%s]: %s", error.code, error.message)

    async def _on_disconnect(self, info: mxb.Disconnect) -> None:
        logger.warning("Соединение потеряно (%s): %s", info.code, info.reason)
