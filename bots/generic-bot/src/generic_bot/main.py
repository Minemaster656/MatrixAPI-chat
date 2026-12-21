"""Точка входа generic-бота."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import sys
from pathlib import Path

from .bot import GenericBot
from .config import CONFIG_FILENAME, BotConfig, ensure_config
from .env import ensure_env, load_env
from .memory import MEMORY_FILENAME, ensure_memory
from .settings import Settings

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
RESET = "\033[0m"
LOGGER_COLORS = {
    "generic_bot.reasoning": "\033[90m",  # серый
    "generic_bot.tools": "\033[32m",  # зелёный
}


class ColorFormatter(logging.Formatter):
    """Красит строки логов по имени логгера, если вывод идёт в терминал."""

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        color = LOGGER_COLORS.get(record.name)
        if color:
            return f"{color}{line}{RESET}"
        return line


def configure_logging() -> None:
    handler = logging.StreamHandler(sys.stderr)
    if sys.stderr.isatty():
        handler.setFormatter(ColorFormatter(LOG_FORMAT))
    else:
        handler.setFormatter(logging.Formatter(LOG_FORMAT))
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        handlers=[handler],
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Универсальный RP-бот MatrixAPI с ИИ-агентом"
    )
    parser.add_argument(
        "data_dir",
        type=Path,
        help="Каталог данных бота (.env, config.json, memory.json)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Только создать/дополнить .env и config.json и выйти",
    )
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    data_dir = args.data_dir.expanduser().resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    env_path = data_dir / ".env"
    config_path = data_dir / CONFIG_FILENAME
    memory_path = data_dir / MEMORY_FILENAME

    env_added = ensure_env(env_path)
    load_env(env_path)

    configure_logging()
    log = logging.getLogger("generic_bot")

    if env_added:
        log.warning(".env дополнен ключами: %s", ", ".join(env_added))

    try:
        config_data, _ = ensure_config(config_path)
        config = BotConfig.from_dict(config_data)
    except ValueError as exc:
        log.error("%s", exc)
        raise SystemExit(1)

    if args.dry_run:
        try:
            ensure_memory(memory_path)
        except ValueError as exc:
            log.error("%s", exc)
            raise SystemExit(1)
        log.info("Dry-run: каталог %s готов (.env, config.json, memory.json)", data_dir)
        return

    try:
        memory = ensure_memory(memory_path)
    except ValueError as exc:
        log.error("%s", exc)
        raise SystemExit(1)

    settings = Settings()
    if not settings.bot_token:
        log.error("MATRIXAPI_BOT_TOKEN не задан в %s", env_path)
        raise SystemExit(1)

    try:
        bot = GenericBot(settings, config, memory)
    except ValueError as exc:
        log.error("%s", exc)
        raise SystemExit(1)

    log.info("Данные: %s", data_dir)
    log.info("Подключение к %s", bot.url)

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
