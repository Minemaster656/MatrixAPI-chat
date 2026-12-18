# MatrixAPI

RP-чат: веб-сайт для людей, FastAPI-бэкенд состояния мира и асинхронная
библиотека-клиент `matrixapibot` для ботов-персонажей.

Архитектура и план: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Структура

- `packages/backend` — бэкенд (`matrixapi`): FastAPI, SQLAlchemy async + aiosqlite, Alembic, Jinja2.
- `packages/matrixapibot` — библиотека для ботов (зависимость только `websockets`).
- `tests` — pytest.
- `examples` — пример бота (появится на этапе 6).
- `data/` — рабочая директория (БД, аватары), в git не попадает.

## Быстрый старт

Нужен [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run alembic -c packages/backend/alembic.ini upgrade head
uv run matrixapi
```

Открыть http://127.0.0.1:33217 — сайт, `/play` — чат, `/healthz` — проверка.

## Конфигурация

Переменные окружения с префиксом `MATRIXAPI_` (или `.env` в корне):

| Переменная | По умолчанию | Что |
|---|---|---|
| `MATRIXAPI_DATA_DIR` | `data` | директория БД и аватаров |
| `MATRIXAPI_DB_URL` | `sqlite+aiosqlite:///<data_dir>/matrixapi.db` | явный URL БД |
| `MATRIXAPI_SECRET_KEY` | dev-заглушка | подпись сессий (обязательно сменить) |
| `MATRIXAPI_BASE_URL` | `http://localhost:33217` | внешний адрес (используется для проверки Origin на WS) |
| `MATRIXAPI_SPAWN_LOCATION` | `square` | локация спавна новых аккаунтов |

## Миграции

Схема меняется **только** через Alembic:

```bash
uv run alembic -c packages/backend/alembic.ini revision --autogenerate -m "что изменилось"
uv run alembic -c packages/backend/alembic.ini upgrade head
```

## Тесты

```bash
uv run pytest
```
