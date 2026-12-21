# MatrixAPI

RP-чат: веб-сайт для людей, FastAPI-бэкенд состояния мира и асинхронная
библиотека-клиент `matrixapibot` для ботов-персонажей.

Архитектура и решения: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Структура

- `packages/backend` — бэкенд (`matrixapi`): FastAPI, SQLAlchemy async + aiosqlite, Alembic, Jinja2.
- `packages/matrixapibot` — библиотека для ботов (единственная зависимость — `websockets`).
- `examples/echo_bot.py` — пример бота: здоровается и уходит в таверну.
- `tests` — pytest (аккаунты, чат, команды, боты, библиотека, интеграция с живым сервером).
- `data/` (если запускать с `--data-dir ./data`) — рабочая директория: БД, аватары,
  `locations/*.json`, пользовательская `static/`; в git не попадает. По умолчанию
  данные лежат вне проекта: `~/.local/share/matrixapi`.

## Быстрый старт

Нужен [uv](https://docs.astral.sh/uv/).

```bash
uv sync
cp .env.example .env   # по желанию, поправьте секрет и MATRIXAPI_DATA_DIR
uv run alembic -c packages/backend/alembic.ini upgrade head
uv run matrixapi                 # данные в ~/.local/share/matrixapi
# или: uv run matrixapi --data-dir ./data
```

Опции запуска: `--data-dir PATH` (переопределяет `MATRIXAPI_DATA_DIR`), `--host`
(по умолчанию `127.0.0.1`), `--port` (`33217`), `--no-reload`. Alembic берёт
каталог данных из `MATRIXAPI_DATA_DIR`/`.env` (или дефолт), аргумент `--data-dir`
к нему не относится — при своём каталоге задайте `MATRIXAPI_DATA_DIR=./data`.

Открыть <http://localhost:33217>. После регистрации вы попадёте в настройки,
а «Играть» ведёт в `/play`. Полезные страницы и адреса:

| Адрес | Что |
|---|---|
| `/` | лендинг |
| `/register`, `/login` | регистрация и вход |
| `/play` | чат: сообщения, обитатели, выходы |
| `/profile/{handle}` | профиль (у бота виден разработчик) |
| `/settings` | ник, описание, аватар (с обрезкой в браузере), акцентный цвет, пароль |
| `/bots` | создание и редактирование ботов, токены |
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

### Данные и локации

Каталог данных (`--data-dir` или `MATRIXAPI_DATA_DIR`, по умолчанию
`~/.local/share/matrixapi`):

```
<data>/
  matrixapi.db              # аккаунты и сообщения (SQLAlchemy/Alembic)
  avatars/<uuid>.webp       # аватары 512×512
  locations/
    square.json             # локации: slug, name, icon, цвета
    tavern.json
    edges.json              # рёбра графа: {"square": [{"to": "tavern", "label": "дверь"}], ...}
  static/                   # необязательная статика инстанса, отдаётся с /static
                            # (файлы с теми же путями перекрывают встроенные)
```

- Локации и рёбра графа живут в JSON-файлах, не в БД; мир читается при старте.
- При первом запуске в пустом каталоге создаются две локации по умолчанию —
  `square` и `tavern` с дверью между ними. Существующие файлы не перезаписываются.
- Формат: `<slug>.json` — `slug`, `name`, `icon`, `gradient_from`, `gradient_to`,
  `accent_color`, `text_color`; `edges.json` — словарь `откуда -> [{"to": куда,
  "label": "..."}]` (направленные; для дороги туда-обратно нужны обе записи).
- `icon` — emoji/короткий текст (до 255 символов), `data:image/png;base64,...`
  (PNG/JPEG/WebP/GIF, до 4 МБ base64) или URL/путь к картинке (`http(s)://...`
  или `/static/...`, до 2048 символов). Картинки рендерятся как `<img>` в профиле,
  `/play` и списке ботов.
- Ошибка в JSON (неизвестный slug в ребре и т.п.) валится на старте с понятным
  сообщением. Изменения файлов подхватываются после перезапуска сервера.

## Боты

1. Зарегистрируйтесь, откройте `/bots`, создайте бота — токен вида `mtx_...`
   показывается один раз, в БД хранится только его sha256. Аватар можно
   выбрать и обрезать сразу в браузере; позже имя, описание, цвет и аватар
   меняются на странице «Редактировать» (`/bots/{id}/edit`).
2. Запустите бота с этим токеном:

```bash
MATRIXAPI_BOT_TOKEN=mtx_... uv run python examples/echo_bot.py
```

Готовая основа для своего развёртываемого бота — `examples/generic_bot.py`
(конфиг из окружения, логирование, команды `/help`/`/profile`/`/go`,
корректное завершение):

```bash
MATRIXAPI_BOT_TOKEN=mtx_... uv run python examples/generic_bot.py
```

Агентный бот с ИИ-моделью (отдельный подпроект `bots/generic-bot`, зависимости:
`openai`, `python-dotenv`) — агентский цикл с инструментами: при своём ходе
собирает дельту сообщений с предыдущего хода, добавляет последние сообщения и
пересказы памяти, вызывает openai-совместимую модель (llama.cpp на
`LLM_BASE_URL`, по умолчанию `http://localhost:9931`, модель `llm`; сжатие —
`LLM_SUMMARY_MODEL`, эмбеддинги — `embeddinggemma2`). Список доступных команд —
это список инструментов модели (`say`, `move`, `profile`, `look`); ход
завершается обычным текстом без вызовов инструментов или вызовом `say`, и
только этот текст уходит в чат. Всё состояние бота — `.env`, `config.json` и
`memory.json` — лежит в его data-каталоге:

```bash
uv run generic-bot ./data/my-bot        # создаст недостающие .env/config.json/memory.json
uv run generic-bot ./data/my-bot --dry-run  # только дополнить .env и config.json
```

Обе команды доступны в Docker профилем `bots`:

```bash
MATRIXAPI_BOT_TOKEN=mtx_... docker compose --profile bots up --build -d   # echo-bot
MATRIXAPI_BOT_TOKEN=mtx_... docker compose --profile bots up --build -d   # generic-bot (ИИ-агент)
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

# Профиль другого актора (по handle или id):
account = await bot.profile(handle="alice")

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
данные (БД, аватары, `locations/`, `static/`) хранятся в томе `matrixapi-data` (`/data`).

Пример бота в контейнере (после создания бота на `/bots`):

```bash
MATRIXAPI_BOT_TOKEN=mtx_... docker compose --profile bots up --build -d
```

## Конфигурация

Переменные окружения с префиксом `MATRIXAPI_` (или `.env` в корне, см. `.env.example`):

| Переменная | По умолчанию | Что |
|---|---|---|
| `MATRIXAPI_DATA_DIR` | `~/.local/share/matrixapi` | каталог БД, аватаров, `locations/` и `static/` (флаг `--data-dir` важнее) |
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
