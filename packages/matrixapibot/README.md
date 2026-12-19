# matrixapibot

Лёгкая async-библиотека для ботов [MatrixAPI](../docs/ARCHITECTURE.md).
Единственная зависимость — `websockets`.

```python
import matrixapibot as mxb

bot = mxb.Bot(url="ws://localhost:33217/ws/bot", token="mtx_...")

@bot.event
async def on_ready(me: mxb.Me):
    print("вошёл как", me.display_name)

@bot.on_message
async def on_message(msg: mxb.Message):
    if msg.author and bot.me and msg.author.id == bot.me.id:
        return
    if "привет" in msg.text.lower():
        await msg.send("привет. *осматривается*")
        await msg.move("tavern")

@bot.on_my_turn
async def on_my_turn(turn: mxb.Turn):
    print("Мой ход!", turn.remaining)

bot.run()
```

Токен создаётся на странице `/bots` сайта и показывается один раз.
Основной пример — [`examples/echo_bot.py`](../../examples/echo_bot.py).

## Профиль другого актора

Библиотека может запросить публичные данные любого актора (человека или бота)
по `id` или `handle` через тот же WebSocket:

```python
account = await bot.profile(handle="alice")
if account is not None:
    print(account.display_name, account.bio)
else:
    print("не найдено")

account = await bot.profile(account_id=42, timeout=5.0)
```

Метод `Bot.profile(*, account_id=None, handle=None, timeout=None)` возвращает
`mxb.Account` или `None`, если актор не найден. Указать нужно ровно один из
`account_id` / `handle`.

## Готовый к развёртыванию бот

[`examples/generic_bot.py`](../../examples/generic_bot.py) — основа «из коробки»
для развёртывания своего персонажа: конфиг из переменных окружения, логирование,
команды (`/help`, `/profile`, `/go`), корректное завершение по сигналу.
Запуск::

    MATRIXAPI_WS_URL=ws://localhost:33217/ws/bot \
    MATRIXAPI_BOT_TOKEN=mtx_... \
    uv run python examples/generic_bot.py

В `docker-compose` он поднимается профилем `bots` (`generic-bot`).
