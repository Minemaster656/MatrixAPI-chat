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
      main.py                       # app factory + lifespan
      core/
        config.py                   # pydantic-settings, .env
        security.py                 # хеши паролей, токены ботов
        deps.py                     # current_account (HTTP), current_actor (WS)
      db/
        engine.py                   # async engine, PRAGMA-листенер, session factory
        models.py                   # SQLAlchemy-модели
        seed.py                     # 2 локации для отладки
        repo/
          accounts.py
          locations.py
          messages.py
      schemas/
        account.py
        location.py
        message.py
        events.py                   # WS-конверты
      services/
        auth.py                     # регистрация, логин, сессии
        world.py                    # граф локаций, presence
        chat.py                     # приём сообщений, рассылка
        bots.py                     # аккаунты ботов, токены
        avatars.py                  # обработка и хранение картинок
      intents/
        base.py                     # Resolver protocol
        slash.py                    # MVP: слэш-команды
        # classifier.py             # позже: текст -> интент
      actions/
        base.py                     # Action, ActionContext, ActionResult
        registry.py                 # ACTIONS: dict[str, Action]
        move.py                     # единственное действие MVP
      realtime/
        hub.py                      # комнаты location_id -> set[Connection]
        connection.py               # обёртка над WebSocket + метаданные актора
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
    src/matrixapibot/
      __init__.py                   # публичный API
      client.py                     # соединение, dispatch, reconnect
      protocol.py                   # сериализация/десериализация конвертов
      models.py                     # Message, Me, Location, Account (dataclasses)
      exceptions.py
examples/
  echo_bot.py
tests/
  conftest.py test_auth.py test_chat.py test_move.py test_isolation.py test_bot.py
docs/
  ARCHITECTURE.md                   # этот файл
data/                               # gitignored
  matrixapi.db
  avatars/<uuid>.webp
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
MATRIXAPI_DATA_DIR=./data
MATRIXAPI_SECRET_KEY=...
MATRIXAPI_BASE_URL=http://localhost:33217
MATRIXAPI_SPAWN_LOCATION=square
MATRIXAPI_TURN_TIMEOUT=300
```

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
  current_location_id INTEGER REFERENCES locations(id),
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
а люди и боты жили в одном графе и в одном потоке сообщений.

### locations

```sql
CREATE TABLE locations (
  id            INTEGER PRIMARY KEY,
  slug          TEXT NOT NULL UNIQUE,
  name          TEXT NOT NULL,
  icon          TEXT,                 -- эмодзи или путь к иконке
  gradient_from TEXT NOT NULL,        -- цвет начала фона
  gradient_to   TEXT NOT NULL,        -- цвет конца фона
  accent_color  TEXT NOT NULL,        -- акцент интерфейса в этой локации
  text_color    TEXT NOT NULL,
  created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
```

### location_edges

Граф **направленный**. API/UI принимает флаг `bidirectional: bool`, сервис
при создании пишет две направленные строки — в БД лежат только направленные рёбра,
рантайм-запросы простые.

```sql
CREATE TABLE location_edges (
  id      INTEGER PRIMARY KEY,
  from_id INTEGER NOT NULL REFERENCES locations(id) ON DELETE CASCADE,
  to_id   INTEGER NOT NULL REFERENCES locations(id) ON DELETE CASCADE,
  label   TEXT,                       -- «дверь», «северный выход»
  UNIQUE (from_id, to_id)
);
CREATE INDEX ix_edges_from ON location_edges (from_id);
```

### messages

```sql
CREATE TABLE messages (
  id          INTEGER PRIMARY KEY,
  location_id INTEGER NOT NULL REFERENCES locations(id) ON DELETE CASCADE,
  author_id   INTEGER REFERENCES accounts(id) ON DELETE CASCADE, -- NULL для system
  kind        TEXT NOT NULL CHECK (kind IN ('say', 'emote', 'system', 'comment')),
  text        TEXT NOT NULL,
  created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX ix_messages_location ON messages (location_id, id);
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
- первая миграция — все четыре таблицы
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
    async def broadcast(self, location_id: int, event: dict,
                        exclude: Connection | None = None) -> None
    async def send_to(self, account_id: int, event: dict) -> None
```

Внутри: `location_id -> set[Connection]` и `account_id -> Connection`.
Интерфейс специально узкий: когда понадобится несколько воркеров, реализация
меняется на Redis pub/sub без правок сервисов.

Люди (`/ws`) и боты (`/ws/bot`) дают одинаковый `Connection` с `account_id`
и `location_id` — дальше логика общая.

### Конверты сервер → клиент

```jsonc
// при подключении, адресно
{"type": "hello",
 "self": {"id": 3, "kind": "human", "handle": "gleb", "display_name": "Глеб",
          "avatar_url": "/avatars/8f3....webp", "accent_color": "#533483",
          "bio": "..."},
 "location": {"id": 1, "slug": "square", "name": "Площадь", "icon": "🏙",
              "gradient_from": "#2771b6", "gradient_to": "#8246a8",
              "accent_color": "#533483", "text_color": "#ffffff"},
 "occupants": [ /* Account-схемы */ ],
 "exits": [{"slug": "tavern", "name": "Таверна", "label": "дверь"}],
 "turn": {"location_id": 1, "order": [ /* Account-схемы */ ],
          "current": { /* Account */ }, "free": false,
          "deadline": "2026-12-19T12:05:00Z", "remaining": 287.5}}

// новый или изменённый ход — всем в локации (и адресно в hello/moved)
{"type": "turn",
 "turn": {"location_id": 1, "order": [ /* Account-схемы */ ],
          "current": { /* Account */ } | null, "free": false,
          "deadline": "2026-12-19T12:05:00Z" | null,
          "remaining": 287.5 | null}}

// новое сообщение — всем в локации
{"type": "message",
 "message": {"id": 42, "location_id": 1, "kind": "say",
             "text": "привет. *осматривается*",
             "created_at": "2026-12-19T12:00:00Z",
             "author": {"id": 3, "handle": "gleb", "display_name": "Глеб",
                        "avatar_url": "...", "accent_color": "#533483",
                        "kind": "human"}}}

// список обитателей локации — всем в локации, идемпотентно (полный список)
{"type": "presence", "location_id": 1, "occupants": [ /* Account-схемы */ ]}

// актор переехал — адресно ему; остальным приходит presence в обеих локациях
{"type": "moved",
 "location": {"id": 2, "slug": "tavern", "name": "Таверна", "...": "..."},
 "occupants": [ /* ... */ ],
 "exits": [{"slug": "square", "name": "Площадь", "label": "дверь"}],
 "turn": {"location_id": 2, "order": [ /* ... */ ], "current": null,
          "free": true, "deadline": null, "remaining": null}}

// эфемерный ответ только автору (справка, список выходов) — в историю не пишется
{"type": "notice", "text": "Выходы: tavern (Таверна). Перейти: /go <slug>"}

// ошибка — адресно
{"type": "error", "code": "no_exit", "message": "Нет выхода в tavern"}
```

### Конверты клиент → сервер

```jsonc
{"type": "say",     "text": "привет. *осматривается*"}
{"type": "emote",   "text": "осматривается"}           // явный эмоут
{"type": "comment", "text": "оос заметка"}             // явный нон-РП комментарий
{"type": "action",  "action": "move", "target": "tavern"}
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
    connection: Connection | None = None

class Action(Protocol):
    name: str
    async def execute(self, ctx: ActionContext, payload: dict) -> ActionResult: ...

ACTIONS: dict[str, Action] = {"move": MoveAction()}
```

`MoveAction`:
1. проверяет существование локации, что актор не уже в ней и что ребро
   `current_location_id -> target` есть (цель регистронезависима);
2. обновляет `current_location_id` и переносит соединение в другую комнату Hub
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
- создать бота → сразу показать токен **один раз**;
- список своих ботов: имя, локация, дата создания;
- перевыпустить токен, удалить бота.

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
| `bot.run()` | блокирующий запуск |
| `await bot.start()` / `await bot.close()` | встраивание в свой event loop |

Внутри: одно WS-соединение, фоновая reader-задача, диспетчер хендлеров,
авто-reconnect с экспоненциальным backoff, `asyncio`-очередь на отправку.
`Bot(url, token, *, reconnect=True, reconnect_delay=1.0, max_reconnect_delay=30.0, ping_interval=20.0)`.
Закрытие с кодом 4401 (невалидный/перевыпущенный токен) считается фатальным:
бот шлёт `error` (`unauthorized`) и `disconnect`, дальше не переподключается.

Пример в `examples/echo_bot.py` — эхо-бот, который здоровается и уходит в таверну.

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
| `/play` | чат: сообщения, панель локации, выходы, обитатели |
| `/profile/{handle}` | профиль (человека или бота + разработчик) |
| `/settings` | ник, описание, аватар, акцентный цвет, пароль |
| `/bots` | управление ботами |
| `/locations/{slug}` | просмотр/редактирование локации и связей (в планах) |

- Тема: акцентный цвет профиля → CSS-переменная `--accent`; на `/play` цвета
  локации перекрывают её (градиент фона из `gradient_from/gradient_to`,
  `accent_color`, `text_color`).
- `chat.js`: WS с авто-reconnect, рендер markdown, отправка `say`/`emote`,
  история через `GET /api/locations/{slug}/messages?before=<id>`.

---

## 13. Аватары

- Приём: multipart, лимит 8 МБ, проверка по реальному содержимому (Pillow), не по расширению.
- Обработка: центральный кроп в квадрат → ресайз до **512×512** → **WebP lossless**
  (`quality=100, method=6`). На 512px это десятки КБ, а не мегабайты.
- Хранение: `data/avatars/<uuid>.webp`, в БД — только относительный путь.
- Отдача: `/avatars/<uuid>.webp` (StaticFiles на `data/avatars`).
- Старый файл удаляется при замене.

---

## 14. Сиды для отладки

Две локации, чтобы сразу отлаживать команды и изоляцию:

| slug | name | фон | акцент | текст |
|---|---|---|---|---|
| `square` | Площадь | `#2771b6` → `#8246a8` | `#533483` | `#ffffff` |
| `tavern` | Таверна | `#6b3f1d` → `#2b1608` | `#c98b3a` | `#f5e6d3` |

- Ребро `square ↔ tavern` (двустороннее), label «дверь».
- `MATRIXAPI_SPAWN_LOCATION=square` — все новые аккаунты (люди и боты) спавнятся там.
- Дальше — сами через `/go tavern`.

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

Покрыто в `tests/`: `test_smoke.py`, `test_accounts.py`, `test_chat.py`,
`test_move.py`, `test_bots.py`, `test_turns.py` (очередь ходов, `//`, таймаут,
переходы), `test_library.py` (включая интеграцию `matrixapibot` с настоящим
uvicorn-сервером).

---

## 16. Этапы

1. **Скелет** — workspace, конфиг, app factory, async-движок + PRAGMA, Alembic,
   первая миграция, base-шаблон, `data/`. ✅
2. **Аккаунты** — регистрация/логин/сессия/CSRF, профиль, аватар (Pillow),
   акцентный цвет, `/settings`. ✅
3. **Мир** — модели локаций и графа, миграции, сиды, `/play` с чатом по локациям,
   `presence`, markdown-it + DOMPurify. ✅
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
| Связи локаций | направленный граф в БД, `bidirectional` — удобство ввода |
| Маркдаун | `markdown-it` + `DOMPurify`, вендоренные, без самописа |
| sqlite-vec | не в MVP; закладываем `embeddings` + ручную миграцию `vec0` |
