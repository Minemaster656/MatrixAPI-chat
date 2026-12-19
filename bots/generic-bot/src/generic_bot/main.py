"""Точка входа generic-бота."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import sys

from .bot import GenericBot
from .env import load_env
from .settings import Settings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Универсальный RP-бот MatrixAPI с ИИ-агентом (openai-совместимая модель)"
    )
    parser.add_argument(
        "--env",
        default=".env",
        help="Путь к .env файлу (по умолчанию .env; если пустой — сгенерируется шаблон)",
    )
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    env_path = load_env(args.env)
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    log = logging.getLogger("generic_bot")
    log.info("Конфиг загружен из %s", env_path)

    settings = Settings()
    if not settings.bot_token:
        log.error("MATRIXAPI_BOT_TOKEN не задан в %s", env_path)
        raise SystemExit(1)

    try:
        bot = GenericBot(settings)
    except ValueError as exc:
        log.error("%s", exc)
        raise SystemExit(1)

    async def _run() -> None:
        loop = asyncio.get_running_loop()
        stop = asyncio.Event()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop.set)
            except NotImplementedError:
                pass
        await bot.start()
        try:
            await stop.wait()
        finally:
            await bot.close()

    try:
        asyncio.run(_run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
