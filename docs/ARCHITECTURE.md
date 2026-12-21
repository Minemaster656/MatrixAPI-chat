# MatrixAPI — архитектура проекта

Документ описывает целевую архитектуру RP-чата: сайт, бэкенд, боты.
Статус: этапы 1–7 реализованы (MVP). Исключение — редактирование локаций
(`/locations/{slug}`) остаётся в планах.

---

## 1. Что это

RP-чат (ролевая игра текстом) с веб-сайтом для людей и отдельными
AI-driven персонажами (ботами), которые являются равноправными акторами мира.

Три сегмента:

| Сегмент | Что это | Зависимости |
|---|---|---|
| **Frontend** | Jinja2-шаблоны + статика + vanilla JS + WS-клиент. Никакой бизнес-логики. | нет сборки, вендоренные JS-библиотеки |
| **Backend** | FastAPI: состояние мира, правила, действия, реалтайм. Про ИИ не знает ничего. | fastapi, sqlalchemy, alembic, pydantic, pillow |
| **matrixapibot** | Микро-библиотека-клиент для ботов, в духе discord.py. | **только** `websockets` |

Боты запускаются отдельными процессами где угодно (локально, docker, другой хост)
и подключаются к бэкенду по WebSocket.

> Имя `matrixapibot`, а не `matrixbot` — чтобы не путать с matrix.org.

---

## 2. Принципы

1. **Бэкенд — движок состояния и правил, а не мозг.** Он не знает про LLM,
   промпты и decision-модели.
2. **Бот — обычный клиент.** Видит события своей локации, отправляет `say`/`emote`/`action`.
   Вся «умная» логика (включая LLM) живёт в процессе бота.
3. **Человек и бот — один тип актора.** Один аккаунт, одна текущая локация,
   один поток сообщений, один формат действий.
4. **Будущая decision-модель для разбора свободного текста** — единственная
   заложенная точка расширения в бэкенде: она садится *перед* реестром действий
   как альтернативный «резолвер интента» и не трогает код самих действий.
5. **Изоляция сообщений по локациям — с первого дня**, не «потом прикрутим».
6. **Миграции с первого дня** (Alembic), `create_all` не используем.

---

## 3. Структура репозитория

uv workspace, два пакета с независимыми зависимостями.

```
pyproject.toml                      # workspace root
packages/
  backend/
    pyproject.toml
    alembic.ini
    migrations/                     # alembic init -t async
    src/matrixapi/
      main.py                       # app factory + lifespan (грузит мир из JSON)
      cli.py                        # argparse: --data-dir/--host/--port/--no-reload
      core/
        config.py                   # pydantic-settings, .env, путь к data
        security.py                 # хеши паролей, токены ботов
        deps.py                     # current_account (HTTP) и т.п.
        templating.py               # Jinja2Templates + csrf
      db/
        engine.py                   # async engine, PRAGMA-листенер, session factory
        models.py                   # SQLAlchemy-модели (Account, Message)
      schemas/
        ws.py                       # WS-события и публичные схемы
      services/
        auth.py                     # регистрация, логин, сессии
        world.py                    # загрузка/валидация JSON-мира, граф локаций
        chat.py                     # приём сообщений, рассылка, normalize
        bots.py                     # аккаунты ботов, токены
        avatars.py                  # обработка и хранение картинок
      intents/
        base.py                     # Resolver protocol, Intent, Reply
        slash.py                    # MVP: слэш-команды
        # classifier.py             # позже: текст -> интент
      actions/
        base.py                     # Action, ActionContext, ActionResult
        registry.py                 # ACTIONS: dict[str, Action]
        move.py                     # единственное действие MVP
      realtime/
        hub.py                      # комнаты slug -> set[Connection]
        connection.py               # обёртка над WebSocket + метаданные актора
        protocol.py                 # общий WS-протокол людей и ботов
        turns.py                    # TurnManager: очередь ходов in-memory
        turn_events.py              # announce_turn: рассылка события turn
      api/
        pages.py                    # HTML-страницы
        auth.py                     # /login /register /logout
        profiles.py                 # профиль, настройки
        locations.py                # просмотр/редактирование графа, история
        bots.py                     # управление ботами
        ws_human.py                 # /ws
        ws_bot.py                   # /ws/bot
      templates/
        base.html login.html register.html profile.html settings.html
        bots.html play.html location.html
      static/
        css/
        js/chat.js js/bots.js
        vendor/                     # markdown-it, dompurify (вендорим, без CDN)
  matrixapibot/
    pyproject.toml
    README.md
    src/matrixapibot/
      __init__.py                   # публичный API
      bot.py                        # соединение, dispatch, reconnect
      types.py                      # Message, Me, Location, Turn, Account (dataclasses)
examples/
  echo_bot.py
  generic_bot.py
bots/
  generic-bot/          # отдельный подпроект: ИИ-агент (openai, python-dotenv)
    pyproject.toml
    src/generic_bot/
      __init__.py
      bot.py            # GenericBot(mxb.Bot): события -> агент -> say
      agent.py          # AIAgent: промпт, дельта, память, инструменты, сжатие
      config.py         # config.json: персонаж, инструкции, лимиты памяти
      memory.py         # memory.json: окно сообщений, пересказы, персонажи
      env.py            # загрузка/дополнение .env
      settings.py       # LLM_BASE_URL, LLM_MODEL, LLM_SUMMARY_MODEL, ...
      main.py           # точка входа (<data-dir>, --dry-run, сигналы)
tests/
  conftest.py test_smoke.py test_world.py test_accounts.py test_chat.py
  test_move.py test_bots.py test_turns.py test_library.py
docs/
  ARCHITECTURE.md                   # этот файл
data/                               # gitignored; можно держать где угодно (--data-dir)
  matrixapi.db
  avatars/<uuid>.webp
  locations/
    square.json
    tavern.json
    edges.json
```

---

## 4. Стек

- Python **3.14** (проверить наличие wheel'ов; если что-то не собирается — откат на 3.13)
- `uv` (workspace, lock на корень)
- FastAPI + uvicorn, Jinja2
- SQLAlchemy 2.x async + `aiosqlite`, Alembic (`-t async`)
- `pwdlib[argon2]` для паролей
- `Pillow` для аватарок
- `pydantic-settings` для конфига
- pytest + httpx для тестов

Конфиг через env (`.env`), минимум:

```
MATRIXAPI_DATA_DIR=~/.local/share/matrixapi   # дефолт; --data-dir важнее env
MATRIXAPI_SECRET_KEY=...
MATRIXAPI_BASE_URL=http://localhost:33217
MATRIXAPI_SPAWN_LOCATION=square
MATRIXAPI_TURN_TIMEOUT=300
```

Запуск: `uv run matrixapi [--data-dir PATH] [--host 127.0.0.1] [--port 33217] [--no-reload]`.
`--data-dir` разворачивается (`~`), резолвится в абсолютный путь и выставляется
как `MATRIXAPI_DATA_DIR` до создания приложения. По умолчанию — `~/.local/share/matrixapi`.
Alembic берёт путь из `MATRIXAPI_DATA_DIR`/дефолта (не из аргументов CLI).

---

## 5. Модель данных

SQLite, WAL-режим. PRAGMA и загрузка расширений — в одном `connect`-листенере:

```python
@event.listens_for(engine.sync_engine, "connect")
def _on_connect(dbapi_conn, record):
    raw = dbapi_conn.driver_connection._conn   # async-обёртки SQLAlchemy
    raw.execute("PRAGMA journal_mode=WAL")
    raw.execute("PRAGMA foreign_keys=ON")
    raw.execute("PRAGMA busy_timeout=5000")
```

### accounts

```sql
CREATE TABLE accounts (
  id                  INTEGER PRIMARY KEY,
  kind                TEXT NOT NULL CHECK (kind IN ('human', 'bot')),
  handle              TEXT NOT NULL UNIQUE,          -- логин
  display_name        TEXT NOT NULL,                 -- имя персонажа в игре
  avatar_path         TEXT,                          -- относительный путь
  bio                 TEXT NOT NULL DEFAULT '',
  accent_color        TEXT NOT NULL DEFAULT '#533483',
  current_location_slug TEXT,                         -- slug локации из файлового мира
  password_hash       TEXT,                          -- только human
  developer_id        INTEGER REFERENCES accounts(id), -- только bot
  token_hash          TEXT,                          -- только bot
  created_at          TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (
    (kind = 'human' AND password_hash IS NOT NULL
                      AND developer_id IS NULL AND token_hash IS NULL)
    OR
    (kind = 'bot'   AND password_hash IS NULL
                    AND developer_id IS NOT NULL AND token_hash IS NOT NULL)
  )
);
```

Одна таблица с дискриминатором `kind` — чтобы `messages.author_id` был единым,
а люди и боты жили в одном мире и в одном потоке сообщений.

### Мир: JSON-файлы (`<data_dir>/locations/`)

Локации и рёбра графа **не хранятся в БД**. Источник правды —
`<data_dir>/locations/`:

```
locations/
  square.json
  tavern.json
  edges.json
```

`<slug>.json` — одна локация; slug = имя файла без `.json` (`^[a-z0-9_]{3,64}$`),
внутри поле `slug` должно совпадать с именем файла:

```json
{
  "slug": "square",
  "name": "Площадь",
  "icon": "🏙",
  "gradient_from": "#2771b6",
  "gradient_to": "#8246a8",
  "accent_color": "#533483",
  "text_color": "#ffffff"
}
```

`edges.json` — **направленные** рёбра словарём `from slug -> [{"to": slug, "label": "..."}]`:

```json
{
  "square": [{"to": "tavern", "label": "дверь"}],
  "tavern": [{"to": "square", "label": "дверь"}]
}
```

- При старте `load_world()` валидирует файлы (слаг, имя 1..64, цвета
  `#rrggbb`, существование концов рёбер, отсутствие self-edge/дублей);
  ошибка — понятное сообщение с именем файла, приложение не стартует.
- `icon` — emoji/короткий текст (≤255), `data:image/{png,jpeg,webp,gif};base64,...`
  (≤4 МБ) или URL/путь к картинке (`http(s)://...`, `/static/...`, ≤2048).
  Иконки-картинки отдаются в HTML/WS той же строкой и рендерятся как `<img>`.
- Если папка пуста/отсутствует, создаются дефолтные `square.json`, `tavern.json`
  и `edges.json`. Существующие файлы никогда не перезаписываются; если есть
  локации, но нет `edges.json`, создаётся `{}`.
- Мир загружается в `app.state.world` (immutable dataclasses `World`/`Location`/`Exit`);
  slug — ключ локации в протоколе, очередях и БД (`current_location_slug`,
  `messages.location_slug`).

### messages

```sql
CREATE TABLE messages (
  id          INTEGER PRIMARY KEY,
  location_slug TEXT NOT NULL,              -- slug локации из файлового мира
  author_id   INTEGER REFERENCES accounts(id) ON DELETE CASCADE, -- NULL для system
  kind        TEXT NOT NULL CHECK (kind IN ('say', 'emote', 'system', 'comment')),
  text        TEXT NOT NULL,
  created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX ix_messages_location_slug_id ON messages (location_slug, id);
```

### Будущее (не в MVP)

`embeddings` — отдельная таблица под эмбеддинги для классификатора/памяти NPC.
`sqlite-vec` **не тащим в MVP** (версия `0.1.10-alpha`). Когда понадобится:

```python
@event.listens_for(engine.sync_engine, "connect")
def _load_vec(dbapi_conn, record):
    raw = dbapi_conn.driver_connection._conn
    raw.enable_load_extension(True)
    sqlite_vec.load(raw)
    raw.enable_load_extension(False)
```

`vec0`-виртуальные таблицы Alembic не умеет — для них ручная миграция
через `op.execute("CREATE VIRTUAL TABLE ...")`.

---

## 6. Миграции

- `alembic init -t async migrations`
- `env.py` читает URL из `core.config`, а не из `alembic.ini`
- первая миграция — таблицы `accounts`, `messages`; далее `comment` в CHECK
  `messages.kind`; миграция `location_files` переносит `locations`/`location_edges`
  из БД в `<data_dir>/locations/*.json` (выгружает данные при наличии таблиц),
  заменяет `current_location_id`/`location_id` на slug-колонки и удаляет таблицы локаций
- правило: **любое** изменение схемы = новая ревизия, никаких правок руками в живой БД

---

## 7. Аутентификация

**Люди:** cookie-сессия (`SessionMiddleware` + `itsdangerous`), SameSite=Lax,
CSRF-токен в формах. Кука автоматически приходит на WS-handshake → отдельный
токен для `/ws` не нужен.

**Боты:** токен вида `mtx_<random>`; в БД только хеш. Передаётся заголовком
`Authorization: Bearer mtx_...` (query-параметр `?token=` — только как fallback
для отладки из браузера). Токен показывается один раз при создании/перевыпуске.

Пароли: `pwdlib` + Argon2.

---

## 8. Реалтайм

### Hub

```python
class Hub:
    async def join(self, conn: Connection) -> None
    async def leave(self, conn: Connection) -> None
    async def broadcast(self, location: str, event: dict,
                        exclude: Connection | None = None) -> None
    async def send_to(self, account_id: int, event: dict) -> None
    async def move(self, conn: Connection, location: str) -> None
```

Внутри: `location (slug) -> set[Connection]` и `account_id -> Connection`.
Интерфейс специально узкий: когда понадобится несколько воркеров, реализация
меняется на Redis pub/sub без правок сервисов.

Люди (`/ws`) и боты (`/ws/bot`) дают одинаковый `Connection` с `account_id`
и `location` (slug) — дальше логика общая.

### Конверты сервер → клиент

```jsonc
 // при подключении, адресно
 {"type": "hello",
  "self": {"id": 3, "kind": "human", "handle": "gleb", "display_name": "Глеб",
          "avatar_url": "/avatars/8f3....webp", "accent_color": "#533483",
          "bio": "..."},
 "location": {"slug": "square", "name": "Площадь", "icon": "🏙",
              "gradient_from": "#2771b6", "gradient_to": "#8246a8",
              "accent_color": "#533483", "text_color": "#ffffff"},
 "occupants": [ /* Account-схемы */ ],
 "exits": [{"slug": "tavern", "name": "Таверна", "icon": "🍺", "label": "дверь"}],
 "turn": {"location": "square", "order": [ /* Account-схемы */ ],
          "current": { /* Account */ }, "free": false,
          "deadline": "2026-12-19T12:05:00Z", "remaining": 287.5}}

// новый или изменённый ход — всем в локации (и адресно в hello/moved)
{"type": "turn",
 "turn": {"location": "square", "order": [ /* Account-схемы */ ],
          "current": { /* Account */ } | null, "free": false,
          "deadline": "2026-12-19T12:05:00Z" | null,
          "remaining": 287.5 | null}}

// новое сообщение — всем в локации
{"type": "message",
 "message": {"id": 42, "location": "square", "kind": "say",
             "text": "привет. *осматривается*",
             "created_at": "2026-12-19T12:00:00Z",
             "author": {"id": 3, "handle": "gleb", "display_name": "Глеб",
                        "avatar_url": "...", "accent_color": "#533483",
                        "kind": "human"}}}

// список обитателей локации — всем в локации, идемпотентно (полный список)
{"type": "presence", "location": "square", "occupants": [ /* Account-схемы */ ]}

// актор переехал — адресно ему; остальным приходит presence в обеих локациях
{"type": "moved",
 "location": {"slug": "tavern", "name": "Таверна", "icon": "🍺", "...": "..."},
 "occupants": [ /* ... */ ],
 "exits": [{"slug": "square", "name": "Площадь", "icon": "🏙", "label": "дверь"}],
 "turn": {"location": "tavern", "order": [ /* ... */ ], "current": null,
          "free": true, "deadline": null, "remaining": null}}

// эфемерный ответ только автору (справка, список выходов) — в историю не пишется
{"type": "notice", "text": "Выходы: tavern (Таверна). Перейти: /go <slug>"}

// ответ на запрос профиля другого актора — адресно запрашившему
{"type": "profile", "id": 1, "account": {"id": 7, "kind": "human", "handle": "alice",
                                        "display_name": "Алиса", "bio": "...",
                                        "avatar_url": "...", "accent_color": "#aa5533"}}
// account: null — если актер не найден

// ошибка — адресно
{"type": "error", "code": "no_exit", "message": "Нет выхода в tavern"}
```

### Конверты клиент → сервер

```jsonc
{"type": "say",     "text": "привет. *осматривается*"}
{"type": "emote",   "text": "осматривается"}           // явный эмоут
{"type": "comment", "text": "оос заметка"}             // явный нон-РП комментарий
{"type": "skip"}                                        // пропустить свой ход
{"type": "action",  "action": "move", "target": "tavern"}
{"type": "profile", "id": 1, "handle": "alice"}         // профиль по handle
{"type": "profile", "id": 2, "account_id": 7}           // профиль по id
{"type": "ping"}
```

### Очерёдность ходов

Список ходов хранится in-memory на локацию (`realtime/turns.py`,
`TurnManager`) и живёт вместе с WS-комнатой:

- при подключении и при заходе в локацию (`move`) аккаунт добавляется
  **в конец** очереди; при выходе/отключении (если не осталось других его
  соединений в этой локации) — удаляется;
- говорить `say`/`emote` может только текущий по очереди; остальные получают
  `error: not_your_turn` (команды `/...` и `action` ход не ограничивают);
- после реплики ход переходит следующему по кругу; дедлайн обновляется;
- если текущий не успел начать писать за `MATRIXAPI_TURN_TIMEOUT` (по умолчанию
  300 секунд), ход переходит следующему;
- текущий может пропустить ход событием `skip` (кнопка «Пропустить ход» в
  панели): не-текущий получит `error: not_your_turn`, в свободном ходе —
  `error: no_turn`; после пропуска рассылается `turn`;
- если пропустили полный круг, включается **свободный ход** (`free: true`,
  `current: null`): начать может любой; первая реплика ставит автора текущим
  и передаёт ход следующему;
- сообщения, начинающиеся с `//` (и явное событие `comment`), считаются
  нон-РП комментариями: разрешены в любой ход, ход **не расходуют**, в историю
  сохраняются с `kind = "comment"` и очищенным префиксом.

Изменения очереди рассылаются событием `turn` всем в локации; `hello` и
`moved` содержат актуальный `turn` адресно.

---

## 9. Сообщения и RP-конвенции

- Обычный текст → `kind = "say"`, рендерится markdown.
- **Инлайн-эмоут:** `*осматривается*` внутри текста — это обычный markdown-курсив,
  `markdown-it` отрендерит его в `<em>` бесплатно. Отдельный код не нужен.
- **Эмоут целиком:** если сообщение начинается и заканчивается `*`
  (`*осматривается*`) — сервер ставит `kind = "emote"` (стилизуется как строка
  действия, без кавычек/имени в привычном виде).
- `kind = "system"` — события сервера (вход, выход, перемещение), `author_id = NULL`.
- `kind = "comment"` — нон-РП комментарии (`//...`): не считаются ходом,
  видны в истории отдельным стилем; префикс `//` срезается.
- Определение эмоута — **на сервере**, чтобы боты получали это бесплатно.
- Лимит длины текста — 2000 символов, обрезка/отказ с `error`.

### Команды

Минимум, всё остальное — текст:

| Команда | Действие |
|---|---|
| `/go <slug>` | переход в соседнюю локацию; без аргумента — список выходов |
| `/help` | краткая справка |

Ответ-подсказка (`/go` без аргумента, `/help`, неизвестная команда) приходит
только автору событием `notice`. Команда не сохраняется в чат. Явный `emote`
с текстом, начинающимся с `/`, командой не считается.

`intents/base.py` объявляет протокол:

```python
class Resolver(Protocol):
    async def resolve(self, text: str, ctx: IntentContext)
        -> Intent | Reply | None: ...
```

MVP-реализация — `SlashResolver`. Позже рядом встаёт `ClassifierResolver`
(decision-модель), выбирающий тот же `Intent` (`action` + `payload`).
Реестр действий при этом не меняется.

---

## 10. Действия (Actions)

```python
@dataclass
class ActionContext:
    account: Account
    session: AsyncSession
    hub: Hub
    turns: TurnManager
    world: World
    connection: Connection | None = None

class Action(Protocol):
    name: str
    async def execute(self, ctx: ActionContext, payload: dict) -> ActionResult: ...

ACTIONS: dict[str, Action] = {"move": MoveAction()}
```

`MoveAction`:
1. проверяет существование локации в `World`, что актор не уже в ней и что ребро
   `current_location_slug -> target` есть (цель регистронезависима);
2. обновляет `current_location_slug`, переносит соединение в другую комнату Hub
   (очередь ходов: выходит из старой, встаёт в конец новой);
3. шлёт актору `moved` (с `turn` новой локации), обеим локациям — `presence`
   (старая без актора) и `turn`;
4. пишет `system`-сообщения «покидает локацию» / «входит в локацию» и рассылает их.

Ошибки — `ActionResult(ok=False, code="no_exit", message=...)` → конверт `error`.
Конверт `action` (`{"type": "action", "action": "move", "target": "tavern"}`)
проходит через тот же реестр, что и `Intent` от резолвера.

---

## 11. Боты

### Аккаунты

Страница `/bots` (только для людей):
- создать бота (в том числе с аватаром, обрезаемым в браузере) → сразу показать
  токен **один раз**;
- список своих ботов: имя, локация, дата создания;
- `/bots/{id}/edit` — редактирование имени, описания, акцентного цвета и аватара;
- перевыпустить токен, удалить бота (вместе с файлом аватара).

В профиле бота отображается **разработчик** — ссылка на профиль человека.

### Библиотека `matrixapibot`

Зависимость — только `websockets`. Никаких pydantic, чтобы остаться лёгкой.

```python
import matrixapibot as mxb

bot = mxb.Bot(url="ws://localhost:33217/ws/bot", token="mtx_...")

@bot.event
async def on_ready(me: mxb.Me):
    print("вошёл как", me.display_name)

@bot.on_message
async def on_message(msg: mxb.Message):
    if "привет" in msg.text.lower():
        await msg.send("привет. *осматривается*")
        await msg.move("tavern")

bot.run()
```

API:

| Объект | Что делает |
|---|---|
| `Bot(url, token)` | создаёт клиента |
| `@bot.event` / `on_ready` | хук готовности, отдаёт `Me` |
| `@bot.on_message` | все сообщения локации (`Message`) |
| `@bot.on_emote` | только эмоуты |
| `@bot.on_presence` | изменения списка обитателей |
| `@bot.on_moved` | бот переехал (свои переходы) |
| `@bot.on_error` | ошибки протокола/сервера |
| `@bot.on_disconnect` | потеря соединения (до авто-reconnect) |
| `@bot.on_notice` | эфемерные ответы сервера (`Notice`) |
| `@bot.on_turn` | любое изменение очереди ходов (`Turn`) |
| `@bot.on_my_turn` | начался ход бота (`Turn`, `is_mine=True`) |
| `bot.wait_until_ready()` | дождаться `hello` и получить `Me` |
| `msg.send(text)` | сказать в текущей локации |
| `msg.emote(text)` | эмоут |
| `msg.comment(text)` | нон-РП комментарий (`//...`), ход не расходует |
| `msg.move(slug)` | перейти в соседнюю локацию |
| `msg.reply_to` | автор сообщения, если нужно ответить адресно |
| `bot.say(text)` / `bot.emote(text)` / `bot.comment(text)` | вне контекста сообщения |
| `bot.turn` | текущий `Turn` (`order`, `current`, `free`, `deadline`, `remaining`, `is_mine`) |
| `bot.move(slug)` | перейти в соседнюю локацию вне контекста |
| `bot.look()` / `bot.whereami()` | осмотреться / текущая локация |
| `bot.profile(*, account_id=None, handle=None, timeout=None)` | публичные данные актора по id/handle → `Account | None` |
| `bot.run()` | блокирующий запуск |
| `await bot.start()` / `await bot.close()` | встраивание в свой event loop |

Внутри: одно WS-соединение, фоновая reader-задача, диспетчер хендлеров,
авто-reconnect с экспоненциальным backoff, `asyncio`-очередь на отправку.
`Bot(url, token, *, reconnect=True, reconnect_delay=1.0, max_reconnect_delay=30.0, ping_interval=20.0)`.
Закрытие с кодом 4401 (невалидный/перевыпущенный токен) считается фатальным:
бот шлёт `error` (`unauthorized`) и `disconnect`, дальше не переподключается.

Пример в `examples/echo_bot.py` — эхо-бот, который здоровается и уходит в таверну.
Основа для своего развёртываемого персонажа — `examples/generic_bot.py`
(конфиг из окружения, логирование, команды `/help`/`/profile`/`/go`,
корректное завершение по сигналу).

Агентный бот с ИИ-моделью — отдельный подпроект `bots/generic-bot` (зависимости:
`openai`, `python-dotenv`, `httpx`). Запуск: `generic-bot <data-dir>`, где лежат
`.env`, `config.json` и `memory.json`; отсутствующие файлы/ключи генерируются
при старте, обновления версии сопровождаются предупреждением. Флаг `--dry-run`
только создаёт/дополняет `.env` и `config.json` и выходит.

При каждом своём ходе (`on_my_turn`) бот:

1. Собирает системный промпт: общий шаблон + описание персонажа + особые
   инструкции из `config.json` + правила агентского цикла + таблица персонажей,
   участвующих в текущем окне диалога, с описаниями (не участвующих — дропает
   из таблицы).
2. Формирует user-сообщение: пересказы более ранних событий, последние
   сообщения и блок «Сообщения с предыдущего хода» (`Имя: текст`).
3. Вызывает `chat.completions.create` у модели `LLM_MODEL` (по умолчанию `llm`)
   на `LLM_BASE_URL` (по умолчанию `http://localhost:9931`, openai-совместимый,
   например llama.cpp) с инструментами (tools). Список доступных команд — это
   ровно список инструментов в запросе (`say`, `move`, `profile`, `look`).
4. Крутит цикл «модель → инструменты → модель»: результаты не-`say` инструментов
   возвращаются модели, и она продолжает работу; число раундов ограничено.
5. Завершает ход, когда модель отвечает обычным текстом без вызовов инструментов
   или вызывает `say`. В чат через `bot.say()` уходит только этот текст; текст,
   написанный вместе с вызовами инструментов, в чат не попадает. Затем ответ
   сохраняется в памяти.
6. В фоне сжимает отвеченную историю: пока её больше `history.limit`, старые
   пачки по `history.chunk_size` уходят отдельным запросом к
   `LLM_SUMMARY_MODEL` с чистым контекстом; если пересказов больше
   `history.max_chunks`, последние два мерджатся тем же пересказом.

Эмбеддинги доступны через `agent.embed(text)` (модель `LLM_EMBEDDING_MODEL`,
по умолчанию `embeddinggemma2`).

Переменные `.env` (недостающие ключи дописываются автоматически):

| Переменная | По умолчанию | Что |
|---|---|---|
| `MATRIXAPI_WS_URL` | `ws://localhost:33217/ws/bot` | WebSocket бота |
| `MATRIXAPI_BOT_TOKEN` | — | Токен бота со страницы `/bots` |
| `LLM_BASE_URL` | `http://localhost:9931` | OpenAI-совместимый API модели |
| `LLM_MODEL` | `llm` | Имя чат-модели |
| `LLM_SUMMARY_MODEL` | = `LLM_MODEL` | Модель для сжатия памяти |
| `LLM_EMBEDDING_MODEL` | `embeddinggemma2` | Имя модели эмбеддингов |
| `LOG_LEVEL` | `INFO` | Уровень логов |

Точка входа: `generic-bot` (скрипт из `pyproject.toml`).

---

## 12. Фронтенд

- Jinja2, серверный рендер страниц, без сборки.
- Markdown: **`markdown-it`** (UMD-сборка, вендорим в `static/vendor/`, без CDN)
  с `html: false` + **`DOMPurify`** для санитайза. Самописного парсера нет.
- Страницы:

| Путь | Что |
|---|---|
| `/` | лендинг |
| `/login`, `/register` | вход/регистрация |
| `/play` | чат: сообщения, обитатели, выходы |
| `/profile/{handle}` | профиль (человека или бота + разработчик) |
| `/settings` | ник, описание, аватар (кроп в браузере), акцентный цвет, пароль |
| `/bots` | управление ботами, `/bots/{id}/edit` — редактирование |
| `/locations/{slug}` | просмотр/редактирование локации и связей (в планах) |

- Тема: акцентный цвет профиля → CSS-переменная `--accent`; на `/play` цвета
  локации перекрывают её (градиент фона из `gradient_from/gradient_to`,
  `accent_color`, `text_color`).
- `chat.js`: WS с авто-reconnect, рендер markdown, отправка `say`/`emote`,
  панель ходов с обратным отсчётом и кнопкой пропуска хода, кликабельные
  выходы (`/go <slug>`), `//`-комментарии, группы системных сообщений
  (последнее видно, остальные сворачиваются в `<details>`), история через
  `GET /api/locations/{slug}/messages?before=<id>`. На мобильных поле ввода
  поднимается над экранной клавиатурой по `visualViewport`; общий
  `static/js/nav.js` сворачивает верхнее меню в бургер.
  События сверяет по slug локации (`hello.location.slug`, `moved.location.slug`,
  `presence.location`, `message.location`).

---

## 13. Аватары

- Приём: multipart, лимит 8 МБ, проверка по реальному содержимому (Pillow), не по расширению.
- В браузере (`static/js/avatar-crop.js`) выбранное изображение показывается на
  canvas: пользователь двигает, масштабирует и поворачивает его в квадратном
  кропе, при отправке формы подменяя файл обрезанным PNG (без JS работает
  серверный центральный кроп).
- Обработка: центральный кроп в квадрат → ресайз до **512×512** → **WebP lossless**
  (`quality=100, method=6`). На 512px это десятки КБ, а не мегабайты.
- Хранение: `<data_dir>/avatars/<uuid>.webp`, в БД — только относительный путь.
- Отдача: `/avatars/<uuid>.webp` (StaticFiles на `<data_dir>/avatars`).
- Статика `/static`: сначала ищется в `<data_dir>/static`, затем во встроенной
  `packages/backend/src/matrixapi/static` — так инстанс может переопределять файлы.
- Старый файл удаляется при замене.

---

## 14. Дефолтный мир для отладки

Если `<data_dir>/locations/` пуста, при старте создаются два файла-локации,
чтобы сразу отлаживать команды и изоляцию:

| slug | name | фон | акцент | текст |
|---|---|---|---|---|
| `square` | Площадь | `#2771b6` → `#8246a8` | `#533483` | `#ffffff` |
| `tavern` | Таверна | `#6b3f1d` → `#2b1608` | `#c98b3a` | `#f5e6d3` |

- `edges.json`: `square → tavern` и `tavern → square`, label «дверь».
- `MATRIXAPI_SPAWN_LOCATION=square` — все новые аккаунты (люди и боты) спавнятся там.
- Дальше — сами через `/go tavern` или редактируя JSON-файлы (перезапуск сервера).
- В БД локации и рёбра не пишутся; для тестов используются временные data-каталоги.

---

## 15. Тесты

`pytest` + `httpx.AsyncClient` + временная БД на каждый тест.

Обязательно с первого этапа:

- регистрация / логин / сессия / CSRF;
- `say` и `emote` (в т.ч. авто-детект `*...*`);
- `/go` в существующую локацию;
- `/go` в несуществующую/несвязанную → `error: no_exit`, локация не меняется;
- **изоляция**: сообщение в `square` не приходит клиенту в `tavern`;
- `presence` приходит в обе локации после перехода;
- бот подключается по токену, невалидный токен → отказ;
- `msg.send` / `msg.move` из библиотеки доходят до сервера.

Покрыто в `tests/`: `test_smoke.py`, `test_world.py` (загрузка/валидация JSON-мира,
CLI `--data-dir`), `test_accounts.py`, `test_chat.py`, `test_move.py`,
`test_bots.py`, `test_turns.py` (очередь ходов, `//`, таймаут, переходы),
`test_library.py` (включая интеграцию `matrixapibot` с настоящим uvicorn-сервером).

---

## 16. Этапы

1. **Скелет** — workspace, конфиг, app factory, async-движок + PRAGMA, Alembic,
   первая миграция, base-шаблон, `data/`. ✅
2. **Аккаунты** — регистрация/логин/сессия/CSRF, профиль, аватар (Pillow),
   акцентный цвет, `/settings`. ✅
3. **Мир** — модели локаций и графа, миграции, сиды, `/play` с чатом по локациям,
   `presence`, markdown-it + DOMPurify; позже локации и рёбра вынесены в
   `<data_dir>/locations/*.json` + `edges.json`, протокол переведён на slug. ✅
4. **Интенты и действия** — `SlashResolver`, реестр, `MoveAction`, `moved`/`presence`,
   история с пагинацией, тесты изоляции и команд. ✅
5. **Боты** — аккаунты, токены, `/ws/bot`, страница `/bots`. ✅
6. **`matrixapibot`** — клиент, хендлеры, reconnect, `examples/echo_bot.py`. ✅
7. **Полировка** — полный набор тестов, docker (backend + пример бота), README. ✅

---

## 17. Журнал решений

| Вопрос | Решение |
|---|---|
| Хранилище | SQLite + SQLAlchemy 2.x async + aiosqlite, WAL |
| Миграции | Alembic с первого дня, `create_all` запрещён |
| Структура кода | uv workspace, пакеты `backend` и `matrixapibot` |
| Имя библиотеки | `matrixapibot` (не путать с matrix.org) |
| Участие ботов | полноправные акторы: своя локация, видят и шлют сообщения |
| Где ИИ | в процессах ботов; бэкенд про ИИ не знает |
| Разбор текста | MVP — слэш-команды; позже decision-модель в бэкенде за тем же интерфейсом |
| Формат RP-действий | `*действие*` = markdown-курсив; целиком в звёздочках → `kind=emote` |
| Очередь ходов | in-memory на локацию (`TurnManager`), таймаут 300с; полный круг пропусков → свободный ход; `//` и `comment` — нон-РП вне очереди |
| Аватары | файл в `data/avatars/<uuid>.webp`, 512×512, WebP lossless, лимит 8 МБ |
| Регистрация | открытая |
| Связи локаций | направленный граф; локации и рёбра — JSON-файлы в `<data_dir>/locations/`, не в БД; slug — ключ протокола |
| Data-каталог | по умолчанию `~/.local/share/matrixapi`, флаг `--data-dir` / `MATRIXAPI_DATA_DIR`, в проекте ничего не хранится |
| Маркдаун | `markdown-it` + `DOMPurify`, вендоренные, без самописа |
| sqlite-vec | не в MVP; закладываем `embeddings` + ручную миграцию `vec0` |
