"""Агентский цикл generic-бота: промпт, дельта сообщений и память."""

from __future__ import annotations

import asyncio
import logging

from openai import AsyncOpenAI

from .config import BotConfig
from .memory import Memory, StoredMessage
from .settings import Settings

logger = logging.getLogger("generic_bot.agent")

SUMMARY_SYSTEM_PROMPT = (
    "Ты кратко пересказываешь фрагменты ролевого чата. "
    "Сохраняй имена персонажей, их действия и важные детали. "
    "Пиши в прошедшем времени, без markdown и без вступлений."
)

# Reasoning-модели тратят часть лимита на размышления, а с инструментами
# ответ может быть длинным; при обрыве по лимиту пробуем ещё раз с большим.
TURN_MAX_TOKENS = 16384
SUMMARY_MAX_TOKENS = 8192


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

    async def run_turn(self) -> str:
        """Формирует контекст, вызывает модель и возвращает ответ."""
        async with self._memory_lock:
            system_prompt = self.build_system_prompt()
            user_content = self.build_turn_content()
            delta_len = len(self.memory.delta())

        text = await self._complete_text(
            model=self.settings.llm_model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            temperature=0.7,
            max_tokens=TURN_MAX_TOKENS,
        )

        if text:
            async with self._memory_lock:
                self.memory.finish_turn(text, delta_len)
                self.memory.save()
            self.schedule_compression()

        return text

    async def _complete_text(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
    ) -> str:
        """Вызывает модель и переспрашивает, если ответ упёрся в лимит токенов."""
        budget = max_tokens
        for attempt in range(2):
            completion = await self._client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=budget,
            )
            choice = completion.choices[0]
            text = (choice.message.content or "").strip()
            if choice.finish_reason != "length":
                return text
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
        return ""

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
