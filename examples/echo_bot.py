"""Эхо-бот MatrixAPI: здоровается, отвечает на «привет» и уходит в таверну.

Запуск::

    MATRIXAPI_BOT_TOKEN=mtx_... uv run python examples/echo_bot.py
"""

import os

import matrixapibot as mxb

URL = os.environ.get("MATRIXAPI_WS_URL", "ws://localhost:33217/ws/bot")
TOKEN = os.environ.get("MATRIXAPI_BOT_TOKEN", "")

bot = mxb.Bot(URL, TOKEN)
greeted = False


def my_turn() -> bool:
    turn = bot.turn
    return bool(
        turn is not None
        and bot.me is not None
        and (turn.free or (turn.current is not None and turn.current.id == bot.me.id))
    )


@bot.event
async def on_ready(me: mxb.Me):
    print(f"Вошел как {me.display_name} (@{me.handle})")


@bot.on_message
async def on_message(msg: mxb.Message):
    if bot.me is not None and msg.author is not None and msg.author.id == bot.me.id:
        return
    if "привет" in msg.text.lower() and my_turn():
        await msg.send("привет. *осматривается*")
        room = bot.look()
        if room is not None and room.location.slug != "tavern":
            await msg.move("tavern")
            await msg.send("*оглядывается в таверне*")


@bot.on_my_turn
async def on_my_turn(turn: mxb.Turn):
    global greeted
    print(f"Мой ход! Осталось {turn.remaining:.0f} с")
    if not greeted and bot.me is not None and my_turn():
        greeted = True
        await bot.say("привет. *осматривается*")
        room = bot.look()
        if room is not None and room.location.slug != "tavern":
            await bot.move("tavern")
            await bot.say("*оглядывается в таверне*")


@bot.on_moved
async def on_moved(moved: mxb.Moved):
    print(f"Теперь я в локации: {moved.location.name}")


@bot.on_error
async def on_error(error: mxb.ServerError):
    print(f"Ошибка сервера [{error.code}]: {error.message}")


@bot.on_disconnect
async def on_disconnect(info: mxb.Disconnect):
    print(f"Соединение потеряно ({info.code}): {info.reason}")


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("Укажите токен бота в MATRIXAPI_BOT_TOKEN")
    bot.run()
