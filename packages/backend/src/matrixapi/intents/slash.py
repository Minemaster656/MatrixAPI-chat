"""Слэш-команды MVP: /help, /go <slug>."""

from matrixapi.intents.base import Intent, IntentContext, Reply, Resolution

HELP_TEXT = (
    "Команды: /go <slug> — перейти в соседнюю локацию, /go — список выходов, "
    "/help — эта справка. Обычный текст — реплика, *действие* — эмоут."
)


class SlashResolver:
    async def resolve(self, text: str, ctx: IntentContext) -> Resolution:
        stripped = text.strip()
        if not stripped.startswith("/"):
            return None
        parts = stripped[1:].split(maxsplit=1)
        command = parts[0].lower() if parts else ""
        argument = parts[1].strip().lower() if len(parts) > 1 else ""

        if command == "help":
            return Reply(HELP_TEXT)

        if command == "go":
            if not argument:
                slug = ctx.account.current_location_slug
                if slug is None or ctx.world.get(slug) is None:
                    return Reply("Ты вне локаций.")
                exits = ctx.world.exits(slug)
                if not exits:
                    return Reply("Отсюда нет выходов.")
                names = ", ".join(
                    f"{edge.to} ({target.name})"
                    for edge in exits
                    if (target := ctx.world.get(edge.to)) is not None
                )
                return Reply(f"Выходы: {names}. Перейти: /go <slug>")
            if " " in argument:
                return Reply("Формат: /go <slug> (без пробелов)")
            return Intent(action="move", payload={"target": argument})

        return Reply(f"Неизвестная команда /{command}. /help — список команд.")


SLASH_RESOLVER = SlashResolver()
