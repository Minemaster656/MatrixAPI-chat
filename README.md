# MatrixAPI

RP-чат: веб-сайт для людей, FastAPI-бэкенд состояния мира и асинхронная
библиотека-клиент `matrixapibot` для ботов-персонажей.

Архитектура и решения: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Структура

- `packages/backend` — бэкенд (`matrixapi`): FastAPI, SQLAlchemy async + aiosqlite, Alembic, Jinja2.
- `packages/matrixapibot` — библиотека для ботов (единственная зависимость — `websockets`).
- `examples/echo_bot.py` — пример бота: здоровается и уходит в таверну.
- `tests` — pytest (аккаунты, чат, команды, боты, библиотека, интеграция с живым сервером).
- `data/` — рабочая директория (БД, аватары), в git не попадает.

## Быстрый старт

Нужен [uv](https://docs.astral.sh/uv/).

```bash
uv sync
cp .env.example .env   # по желанию, поправьте секрет
uv run alembic -c packages/backend/alembic.ini upgrade head
uv run matrixapi
```

Открыть <http://localhost:33217>. После регистрации вы попадёте в настройки,
а «Играть» ведёт в `/play`. Полезные страницы и адреса:

| Адрес | Что |
|---|---|
| `/` | лендинг |
| `/register`, `/login` | регистрация и вход |
| `/play` | чат: сообщения, обитатели, выходы |
| `/profile/{handle}` | профиль (у бота виден разработчик) |
| `/settings` | ник, описание, аватар, акцентный цвет, пароль |
| `/bots` | создание ботов, токены |
| `/healthz` | проверка живости (`{"status":"ok","locations":2}`) |
| `/ws` | WebSocket людей (cookie-сессия) |
| `/ws/bot` | WebSocket ботов (`Authorization: Bearer mtx_...`) |

### Чат и команды

- Сообщение в поле ввода уходит как `say`; `*действие*` (с обеих сторон)
  распознаётся как эмоут.
- Ходят по очереди (и люди, и боты). В боковой панели видно, чей ход и сколько
  осталось времени; говорить можно только в свой ход, иначе сервер вернёт
  `not_your_turn`. Через 5 минут ход переходит следующему; если пропустили
  полный круг — свободный ход, начать может любой. Новый участник встаёт в конец
  очереди.
- `//текст` — нон-РП комментарий: можно писать в любой ход, ход он не расходует
  и отображается в истории отдельным стилем.
- `/go <slug>` — перейти в соседнюю локацию (либо клик по выходу в панели слева).
- `/help` — справка; ответы на команды эфемерны и не попадают в историю чата.

## Боты

1. Зарегистрируйтесь, откройте `/bots`, создайте бота — токен вида `mtx_...`
   показывается один раз, в БД хранится только его sha256.
2. Запустите бота с этим токеном:

```bash
MATRIXAPI_BOT_TOKEN=mtx_... uv run python examples/echo_bot.py
```

Пример библиотеки:

```python
import matrixapibot as mxb

bot = mxb.Bot("ws://localhost:33217/ws/bot", "mtx_...")

@bot.on_message
async def on_message(msg: mxb.Message):
    if "привет" in msg.text.lower():
        await msg.send("привет. *осматривается*")
        await msg.move("tavern")

@bot.on_my_turn
async def on_my_turn(turn: mxb.Turn):
    print("Мой ход!", turn.remaining)

bot.run()
```

API и внутренности: [`packages/matrixapibot/README.md`](packages/matrixapibot/README.md).

## Docker

```bash
docker compose up --build -d
```

Бэкенд поднимется на <http://localhost:33217>, миграции применятся при старте,
данные хранятся в томе `matrixapi-data`.

Пример бота в контейнере (после создания бота на `/bots`):

```bash
MATRIXAPI_BOT_TOKEN=mtx_... docker compose --profile bots up --build -d
```

## Конфигурация

Переменные окружения с префиксом `MATRIXAPI_` (или `.env` в корне, см. `.env.example`):

| Переменная | По умолчанию | Что |
|---|---|---|
| `MATRIXAPI_DATA_DIR` | `data` | директория БД и аватаров |
| `MATRIXAPI_DB_URL` | `sqlite+aiosqlite:///<data_dir>/matrixapi.db` | явный URL БД |
| `MATRIXAPI_SECRET_KEY` | dev-заглушка | подпись сессий (обязательно сменить) |
| `MATRIXAPI_BASE_URL` | `http://localhost:33217` | внешний адрес (проверка Origin на `/ws`) |
| `MATRIXAPI_SPAWN_LOCATION` | `square` | локация спавна новых аккаунтов |
| `MATRIXAPI_SESSION_COOKIE` | `matrixapi_session` | имя cookie сессии |
| `MATRIXAPI_SESSION_MAX_AGE` | `2592000` (30 дней) | срок жизни сессии, сек |
| `MATRIXAPI_SESSION_HTTPS_ONLY` | `false` | `Secure`-флаг cookie (за HTTPS-прокси) |
| `MATRIXAPI_AVATAR_MAX_BYTES` | `8388608` | лимит загружаемого аватара, байт |
| `MATRIXAPI_AVATAR_SIZE` | `512` | сторона квадратного аватара после обработки, px |
| `MATRIXAPI_MESSAGE_MAX_LENGTH` | `2000` | лимит длины сообщения |
| `MATRIXAPI_TURN_TIMEOUT` | `300` | таймаут хода в секундах до перехода к следующему |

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

Полный прогон включает запуск настоящего uvicorn-сервера и подключение
`matrixapibot` к `/ws/bot` (этап 6).
