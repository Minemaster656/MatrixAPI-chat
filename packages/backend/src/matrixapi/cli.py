"""CLI бэкенда: путь к данным задаётся до загрузки приложения.

Пример::

    matrixapi --data-dir ~/.local/share/matrixapi
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 33217


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="matrixapi",
        description="MatrixAPI backend: RP-чат, файловый мир и WebSocket.",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help=(
            "папка данных (БД, аватары, locations/). "
            "По умолчанию MATRIXAPI_DATA_DIR или ~/.local/share/matrixapi"
        ),
    )
    parser.add_argument("--host", default=DEFAULT_HOST, help="адрес uvicorn")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="порт uvicorn")
    parser.add_argument(
        "--no-reload",
        action="store_true",
        help="отключить автоперезагрузку uvicorn",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    env_data_dir = os.environ.get("MATRIXAPI_DATA_DIR")
    data_dir = args.data_dir or (Path(env_data_dir) if env_data_dir else None)
    if data_dir is None:
        from matrixapi.core.config import DEFAULT_DATA_DIR

        data_dir = DEFAULT_DATA_DIR
    data_dir = data_dir.expanduser().resolve()
    os.environ["MATRIXAPI_DATA_DIR"] = str(data_dir)

    # Настройки могли быть закешированы при импорте — сбрасываем перед uvicorn.
    from matrixapi.core.config import get_settings

    get_settings.cache_clear()

    import uvicorn

    uvicorn.run(
        "matrixapi.main:app",
        host=args.host,
        port=args.port,
        reload=not args.no_reload,
    )


if __name__ == "__main__":
    main()
