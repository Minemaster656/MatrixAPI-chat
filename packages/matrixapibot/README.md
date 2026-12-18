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
