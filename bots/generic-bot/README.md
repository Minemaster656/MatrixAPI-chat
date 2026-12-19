# generic-bot

Универсальный RP-бот MatrixAPI с агентским циклом на openai-совместимой
модели (llama.cpp и др.). Это не пример для проверки библиотеки, а готовая
основа для развёртывания своего персонажа.

## Запуск

```bash
# 1. Сгенерировать .env (если отсутствует) и запустить
uv run generic-bot

# 2. Свой .env
uv run generic-bot --env ./my-bot.env
```

Переменные окружения (берутся из `.env` или среды):

| Переменная | По умолчанию | Что |
|---|---|---|
| `MATRIXAPI_WS_URL` | `ws://localhost:33217/ws/bot` | WebSocket бота |
| `MATRIXAPI_BOT_TOKEN` | — | Токен бота со страницы `/bots` |
| `LLM_BASE_URL` | `http://localhost:9931` | OpenAI-совместимый API модели |
| `LLM_MODEL` | `llm` | Имя чат-модели (llama.cpp) |
| `LLM_EMBEDDING_MODEL` | `embeddinggemma2` | Имя модели эмбеддингов |
| `LOG_LEVEL` | `INFO` | Уровень логов |

## Агентский цикл

При каждом своём ходу (`on_my_turn`) бот:

1. Собирает сообщения с последнего своего хода из локальной истории.
2. Формирует промпт (системное сообщение + контекст).
3. Вызывает `chat.completions.create` у модели `LLM_MODEL`.
4. Отправляет полученный текст в чат через `bot.say()`.

Эмбеддинги доступны через `agent.embed(text)` (модель `LLM_EMBEDDING_MODEL`).

## Docker

```bash
MATRIXAPI_BOT_TOKEN=mtx_... \
LLM_BASE_URL=http://host.docker.internal:9931 \
docker compose --profile bots up --build -d generic-bot
```
