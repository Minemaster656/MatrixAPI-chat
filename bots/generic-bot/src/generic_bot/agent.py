"""Агентский цикл generic-бота: промпт, дельта сообщений и память."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import TYPE_CHECKING, Any

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessage

from .config import BotConfig
from .memory import Memory, StoredMessage
from .settings import Settings

if TYPE_CHECKING:
    import matrixapibot as mxb

logger = logging.getLogger("generic_bot.agent")
reasoning_logger = logging.getLogger("generic_bot.reasoning")
tools_logger = logging.getLogger("generic_bot.tools")

SUMMARY_SYSTEM_PROMPT = (
    "Ты кратко пересказываешь фрагменты ролевого чата. "
    "Сохраняй имена персонажей, их действия и важные детали. "
    "Пиши в прошедшем времени, без markdown и без вступлений."
)

# Reasoning-модели тратят часть лимита на размышления, а с инструментами
# ответ может быть длинным; при обрыве по лимиту пробуем ещё раз с большим.
TURN_MAX_TOKENS = 16384
SUMMARY_MAX_TOKENS = 8192

# Сколько раундов «модель -> инструменты -> модель» допускаем за один ход.
MAX_TOOL_ROUNDS = 8

AGENT_RULES = (
    "Ты работаешь в агентском цикле с инструментами. Доступные команды — это "
    "инструменты (tools), переданные вместе с запросом; отдельного списка команд нет.\n\n"
    "Правила хода:\n"
    "- В чат попадает только одно из двух: обычный текст твоего ответа без вызовов "
    "инструментов ИЛИ текст, переданный инструменту say. Любой из этих вариантов "
    "завершает твой ход.\n"
    "- Текст, который ты пишешь вместе с вызовами инструментов, в чат не отправляется — "
    "это твои внутренние рассуждения.\n"
    "- say отправляет сообщение в чат и завершает ход; не вызывай после него другие "
    "инструменты.\n"
    "- Остальные инструменты выполняют действие и возвращают результат; ход они не "
    "завершают. После них продолжай, пока не отправишь сообщение в чат через say или "
    "обычным текстом без вызовов инструментов.\n"
    "- В say текст целиком в *звёздочках* станет эмоутом, а // в начале — нон-РП "
    "комментарием.\n"
    "- Если действовать не нужно, просто ответь обычным текстом без вызовов инструментов."
)

TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "say",
            "description": (
                "Отправить сообщение в чат и завершить ход. Обычный текст — реплика; "
                "текст целиком в *звёздочках* — эмоут; текст, начинающийся с //, — "
                "нон-РП комментарий. После say не вызывай другие инструменты."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": "Текст сообщения, который увидят в чате.",
                    }
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "move",
            "description": "Перейти в соседнюю локацию по slug. Ход не завершает.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {
                        "type": "string",
                        "description": "Slug локации назначения.",
                    }
                },
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "profile",
            "description": (
                "Посмотреть публичный профиль персонажа по handle (нику). "
                "Ход не завершает."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "handle": {
                        "type": "string",
                        "description": "Handle персонажа без @.",
                    }
                },
                "required": ["handle"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "look",
            "description": (
                "Осмотреться: текущая локация, обитатели и выходы. Ход не завершает."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
]


class AIAgent:
    """Собирает контекст хода, вызывает модель и ведёт память."""

    def __init__(self, settings: Settings, config: BotConfig, memory: Memory) -> None:
        self.settings = settings
        self.config = config
        self.memory = memory
        self.bot_name = ""
        self._client = AsyncOpenAI(
            base_url=f"{settings.llm_base_url.rstrip('/')}/v1",
            api_key=settings.bot_token or "dummy",
        )
        self._memory_lock = asyncio.Lock()
        self._compression_task: asyncio.Task[None] | None = None
        self._compression_pending = False

    # --- память ---

    async def add_message(self, message: StoredMessage, *, bio: str = "") -> None:
        """Добавляет входящее сообщение в память и запускает сжатие."""
        async with self._memory_lock:
            self.memory.add_message(message, bio=bio)
            self.memory.save()
        self.schedule_compression()

    async def close(self) -> None:
        """Останавливает фоновое сжатие."""
        task = self._compression_task
        self._compression_task = None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    # --- промпты ---

    def build_system_prompt(self) -> str:
        """Общий шаблон + персонаж + инструкции + таблица персонажей."""
        parts: list[str] = []

        if self.config.system_prompt:
            parts.append(self.config.system_prompt)

        name = self.config.character_name or self.bot_name
        if self.config.character_description:
            header = f"Твой персонаж: {name}" if name else "Твой персонаж"
            parts.append(f"{header}\n{self.config.character_description}")

        if self.config.instructions:
            parts.append("Особые инструкции:\n" + self.config.instructions)

        parts.append(AGENT_RULES)

        table = self.character_table()
        if table:
            parts.append(table)

        return "\n\n".join(parts)

    def character_table(self) -> str:
        """Таблица персонажей, участвующих в текущем окне диалога."""
        participants = self.memory.participants()
        if not participants:
            return ""

        rows: list[str] = []
        for name, bio in participants.items():
            description = self.config.characters.get(name) or bio
            if description:
                rows.append(f"- {name}: {description}")
            else:
                rows.append(f"- {name}")
        return "Персонажи в диалоге:\n" + "\n".join(rows)

    def build_turn_content(self) -> str:
        """Пользовательское сообщение: пересказы, последние сообщения, дельта."""
        delta = self.memory.delta()
        older = self.memory.older()
        parts: list[str] = []

        if self.memory.summaries:
            parts.append(
                "Краткое содержание более ранних событий:\n"
                + "\n".join(f"- {summary}" for summary in self.memory.summaries)
            )

        if older:
            parts.append(
                "Последние сообщения в чате:\n"
                + "\n".join(message.to_prompt_line() for message in older)
            )

        if delta:
            delta_text = "\n".join(message.to_prompt_line() for message in delta)
        else:
            delta_text = "(новых сообщений не было)"
        parts.append("Сообщения с предыдущего хода:\n" + delta_text)

        return "\n\n".join(parts)

    # --- ход ---

    async def run_turn(self, bot: mxb.Bot) -> str:
        """Ведёт агентский цикл и возвращает текст для отправки в чат.

        Ход завершается, когда модель отвечает обычным текстом без вызовов
        инструментов или вызывает ``say``. Остальные инструменты выполняются
        и возвращают результат модели, ничего не отправляя в чат.
        """
        async with self._memory_lock:
            system_prompt = self.build_system_prompt()
            user_content = self.build_turn_content()
            delta_len = len(self.memory.delta())

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ]
        reply = ""

        for _ in range(MAX_TOOL_ROUNDS):
            message = await self._complete_message(
                model=self.settings.llm_model,
                messages=messages,
                temperature=0.7,
                max_tokens=TURN_MAX_TOKENS,
                tools=TOOLS,
            )
            if message is None:
                break

            tool_calls = list(message.tool_calls or ())
            self._log_reasoning(message, include_content=bool(tool_calls))
            if not tool_calls:
                reply = (message.content or "").strip()
                break

            messages.append(self._assistant_message(message))
            for call in tool_calls:
                tools_logger.info(
                    "→ %s(%s)", call.function.name, call.function.arguments
                )
                result, ends_turn = await self._execute_tool(
                    bot, call.function.name, call.function.arguments
                )
                tools_logger.info("← %s: %s", call.function.name, result)
                if ends_turn:
                    reply = result
                    break
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": result,
                    }
                )
            if reply:
                break
        else:
            logger.error(
                "Модель не завершила ход за %d раундов инструментов", MAX_TOOL_ROUNDS
            )

        if reply:
            async with self._memory_lock:
                self.memory.finish_turn(reply, delta_len)
                self.memory.save()
            self.schedule_compression()

        return reply

    async def _execute_tool(
        self,
        bot: mxb.Bot,
        name: str,
        raw_arguments: str,
    ) -> tuple[str, bool]:
        """Выполняет инструмент; возвращает (результат, завершает_ли_ход)."""
        try:
            arguments = json.loads(raw_arguments or "{}")
        except TypeError, ValueError:
            return (f"Ошибка: аргументы инструмента {name} — невалидный JSON.", False)
        if not isinstance(arguments, dict):
            return (
                f"Ошибка: аргументы инструмента {name} должны быть объектом.",
                False,
            )

        if name == "say":
            text = str(arguments.get("text") or "").strip()
            if not text:
                return ("Ошибка: say требует непустой text.", False)
            return (text, True)

        if name == "move":
            target = str(arguments.get("target") or "").strip().lower()
            if not target:
                return ("Ошибка: move требует target — slug локации.", False)
            room = bot.look()
            if room is None:
                return ("Ошибка: текущая локация неизвестна.", False)
            exits = {exit_.slug: exit_.name for exit_ in room.exits}
            if target not in exits:
                available = (
                    ", ".join(f"{slug} ({title})" for slug, title in exits.items())
                    or "нет"
                )
                return (
                    f"Ошибка: нет выхода в {target}. Доступные выходы: {available}.",
                    False,
                )
            await bot.move(target)
            return (f"Переход в {target} ({exits[target]}) запрошен.", False)

        if name == "profile":
            handle = str(arguments.get("handle") or "").strip().lstrip("@")
            if not handle:
                return ("Ошибка: profile требует handle.", False)
            try:
                account = await bot.profile(handle=handle, timeout=5.0)
            except Exception:
                logger.exception("Инструмент profile: ошибка запроса")
                return ("Ошибка: не удалось получить профиль.", False)
            if account is None:
                return (f"Актер @{handle} не найден.", False)
            bio = f" Описание: {account.bio}" if account.bio else ""
            return (
                f"Профиль @{account.handle}: {account.display_name} "
                f"({account.kind}).{bio}",
                False,
            )

        if name == "look":
            room = bot.look()
            if room is None:
                return ("Текущая локация неизвестна.", False)
            occupants = (
                ", ".join(account.display_name for account in room.occupants)
                or "никого"
            )
            exits = (
                ", ".join(f"{exit_.slug} ({exit_.name})" for exit_ in room.exits)
                or "нет"
            )
            return (
                f"Локация: {room.location.name} ({room.location.slug}). "
                f"Обитатели: {occupants}. Выходы: {exits}.",
                False,
            )

        return (f"Ошибка: неизвестный инструмент {name}.", False)

    def _log_reasoning(
        self, message: ChatCompletionMessage, *, include_content: bool
    ) -> None:
        """Пишет в лог размышления модели (отдельно от текста для чата)."""
        parts: list[str] = []
        for value in (
            getattr(message, "reasoning_content", None),
            getattr(message, "reasoning", None),
        ):
            if isinstance(value, str) and value.strip():
                parts.append(value.strip())
        extra = getattr(message, "model_extra", None)
        if isinstance(extra, dict):
            for key in ("reasoning_content", "reasoning"):
                value = extra.get(key)
                if isinstance(value, str) and value.strip():
                    parts.append(value.strip())
        if include_content and message.content and message.content.strip():
            parts.append(message.content.strip())

        seen: set[str] = set()
        for part in parts:
            if part in seen:
                continue
            seen.add(part)
            reasoning_logger.info("%s", part)

    def _assistant_message(self, message: ChatCompletionMessage) -> dict[str, Any]:
        """Приводит ответ модели к формату сообщения для следующего запроса."""
        payload: dict[str, Any] = {
            "role": "assistant",
            "content": message.content,
        }
        tool_calls = list(message.tool_calls or ())
        if tool_calls:
            payload["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.function.name,
                        "arguments": call.function.arguments,
                    },
                }
                for call in tool_calls
            ]
        return payload

    async def _complete_message(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float,
        max_tokens: int,
        tools: list[dict[str, Any]] | None = None,
    ) -> ChatCompletionMessage | None:
        """Вызывает модель; при обрыве по лимиту пробует с большим лимитом."""
        budget = max_tokens
        for attempt in range(2):
            kwargs: dict[str, Any] = {
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": budget,
            }
            if tools:
                kwargs["tools"] = tools
                kwargs["tool_choice"] = "auto"
            completion = await self._client.chat.completions.create(**kwargs)
            choice = completion.choices[0]
            if choice.finish_reason != "length":
                return choice.message
            logger.warning(
                "Ответ модели %s обрезан по лимиту %d токенов (попытка %d)",
                model,
                budget,
                attempt + 1,
            )
            budget *= 2
        logger.error(
            "Ответ модели %s обрезан даже после увеличения лимита до %d токенов",
            model,
            budget,
        )
        return None

    async def _complete_text(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float,
        max_tokens: int,
    ) -> str:
        """Вызывает модель и возвращает текст (для сжатия памяти)."""
        message = await self._complete_message(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        return (message.content or "").strip() if message is not None else ""

    # --- сжатие памяти ---

    def schedule_compression(self) -> None:
        """Запускает сжатие в фоне; повторный вызов ставит задачу в очередь."""
        if self._compression_task is not None and not self._compression_task.done():
            self._compression_pending = True
            return
        self._compression_pending = False
        self._compression_task = asyncio.create_task(self._compression_loop())

    async def _compression_loop(self) -> None:
        try:
            while True:
                await self._compress_once()
                if not self._compression_pending:
                    break
                self._compression_pending = False
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Ошибка фонового сжатия памяти")

    async def _compress_once(self) -> None:
        history = self.config.history

        while True:
            async with self._memory_lock:
                chunk = self.memory.peek_chunk(history.limit, history.chunk_size)
                if not chunk:
                    break
            summary = await self._summarize_messages(chunk)
            async with self._memory_lock:
                self.memory.pop_front(len(chunk))
                self.memory.summaries.append(summary)
                self.memory.save()

        while True:
            async with self._memory_lock:
                pair = self.memory.last_summaries_pair(history.max_chunks)
                if pair is None:
                    break
            merged = await self._summarize_text("\n".join(pair))
            async with self._memory_lock:
                self.memory.merge_last_summaries(merged)
                self.memory.save()

    async def _summarize_messages(self, messages: list[StoredMessage]) -> str:
        text = "\n".join(message.to_prompt_line() for message in messages)
        return await self._summarize_text(text)

    async def _summarize_text(self, text: str) -> str:
        summary = await self._complete_text(
            model=self.settings.llm_summary_model,
            messages=[
                {"role": "system", "content": SUMMARY_SYSTEM_PROMPT},
                {"role": "user", "content": "Сожми этот фрагмент:\n" + text},
            ],
            temperature=0.3,
            max_tokens=SUMMARY_MAX_TOKENS,
        )
        return summary or text

    # --- прочее ---

    async def embed(self, text: str) -> list[float]:
        """Эмбеддинг текста через модель эмбеддингов."""
        resp = await self._client.embeddings.create(
            model=self.settings.llm_embedding_model,
            input=text,
        )
        return resp.data[0].embedding  # type: ignore[no-any-return]
