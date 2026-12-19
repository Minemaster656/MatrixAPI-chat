"""Универсальный бот MatrixAPI, готовый к развёртыванию «из коробки».

Это не пример для проверки библиотеки, а основа под своего персонажа:
наследуйте :class:`GenericBot` и переопределите обработчики под свою логику.

Запуск::

    MATRIXAPI_WS_URL=ws://localhost:33217/ws/bot \
    MATRIXAPI_BOT_TOKEN=mtx_... \
    uv run python examples/generic_bot.py

Все настройки берутся из переменных окружения (см. ``.env.example``).
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys

import matrixapibot as mxb

logger = logging.getLogger("generic_bot")


class GenericBot(mxb.Bot):
    """База готового к развёртыванию бота: конфиг из env, логирование, команды."""

    def __init__(self) -> None:
        url = os.environ.get("MATRIXAPI_WS_URL", "ws://localhost:33217/ws/bot")
        token = os.environ.get("MATRIXAPI_BOT_TOKEN", "")
        if not token:
            raise RuntimeError("MATRIXAPI_BOT_TOKEN не задан (см. .env.example)")
        super().__init__(url, token)

        self.greeted = False

        self.event(self._on_ready)
        self.on_message(self._on_message)
        self.on_my_turn(self._on_my_turn)
        self.on_error(self._on_error)
        self.on_disconnect(self._on_disconnect)

    # --- события ---

    async def _on_ready(self, me: mxb.Me) -> None:
        where = self.whereami()
        logger.info(
            "Вошёл как %s (@%s), id=%s, локация=%s",
            me.display_name,
            me.handle,
            me.id,
            where.slug if where else "?",
        )

    async def _on_message(self, msg: mxb.Message) -> None:
        if self.me is not None and msg.author is not None and msg.author.id == self.me.id:
            return

        text = msg.text.strip()
        if text.startswith("/"):
            await self._handle_command(msg, text)
            return

        # По умолчанию отвечаем на приветствие, если наш ход.
        if "привет" in text.lower() and self._my_turn():
            await msg.send("привет. *осматривается*")
            room = self.look()
            if room is not None and room.location.slug != "tavern":
                await msg.move("tavern")
                await msg.send("*оглядывается в таверне*")

    async def _on_my_turn(self, turn: mxb.Turn) -> None:
        logger.info("Мой ход! Осталось %.0f с", turn.remaining or 0)
        if not self.greeted and self.me is not None:
            self.greeted = True
            await self.say("привет. *осматривается*")
            room = self.look()
            if room is not None and room.location.slug != "tavern":
                await self.move("tavern")
                await self.say("*оглядывается в таверне*")

    async def _on_error(self, error: mxb.ServerError) -> None:
        logger.error("Ошибка сервера [%s]: %s", error.code, error.message)

    async def _on_disconnect(self, info: mxb.Disconnect) -> None:
        logger.warning("Соединение потеряно (%s): %s", info.code, info.reason)

    # --- команды ---

    def _my_turn(self) -> bool:
        turn = self.turn
        return bool(
            turn is not None
            and self.me is not None
            and (turn.free or (turn.current is not None and turn.current.id == self.me.id))
        )

    async def _handle_command(self, msg: mxb.Message, text: str) -> None:
        parts = text.split(maxsplit=1)
        command = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""

        if command == "/help":
            await msg.send(
                "Команды: /help — справка, /profile <ник> — профиль актера, "
                "/go <локация> — перейти, //текст — нон-РП комментарий."
            )
            return

        if command == "/profile":
            if not arg:
                await msg.send("Укажите ник: /profile <ник>")
                return
            if not self._my_turn():
                await msg.send("Сейчас не ваш ход — профиль можно посмотреть позже.")
                return
            account = await self.profile(handle=arg, timeout=5.0)
            if account is None:
                await msg.send(f"Актера @{arg} не найдено.")
            else:
                bio = f" — {account.bio}" if account.bio else ""
                await msg.send(
                    f"Профиль @{account.handle}: {account.display_name}{bio}"
                )
            return

        if command == "/go":
            if not arg:
                await msg.send("Укажите локацию: /go <slug>")
                return
            if not self._my_turn():
                await msg.send("Сейчас не ваш ход.")
                return
            await msg.move(arg)
            return

        await msg.send(f"Неизвестная команда: {command}. Напишите /help.")

    # --- запуск ---

    def run(self) -> None:
        """Блокирующий запуск с корректным завершением по SIGINT/SIGTERM."""

        async def _main() -> None:
            loop = asyncio.get_running_loop()
            stop = asyncio.Event()

            for sig in (signal.SIGINT, signal.SIGTERM):
                try:
                    loop.add_signal_handler(sig, stop.set)
                except NotImplementedError:
                    # Windows: сигнаторы не поддерживаются.
                    pass

            await self.start()
            try:
                await stop.wait()
            finally:
                await self.close()

        try:
            asyncio.run(_main())
        except KeyboardInterrupt:
            pass


def main() -> None:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    try:
        bot = GenericBot()
    except RuntimeError as exc:
        logger.error("%s", exc)
        raise SystemExit(1)
    bot.run()


if __name__ == "__main__":
    main()
