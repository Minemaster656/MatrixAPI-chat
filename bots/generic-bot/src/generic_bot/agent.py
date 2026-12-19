"""Агентский цикл generic-бота: контекст хода -> openai-совместимая модель -> ответ в чат."""

from __future__ import annotations

from openai import AsyncOpenAI

from .settings import Settings


class AIAgent:
    """Ведёт историю сообщений и генерирует ответ хода через LLM."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client = AsyncOpenAI(
            base_url=f"{settings.llm_base_url.rstrip('/')}/v1",
            api_key=settings.bot_token or "dummy",
        )
        # История сообщений локации: {"role": "user"/"assistant", "content": str}
        self._history: list[dict[str, str]] = []

    def add_message(
        self,
        author: str,
        text: str,
        kind: str = "say",
        is_bot: bool = False,
    ) -> None:
        """Добавляет сообщение в историю контекста."""
        role = "assistant" if is_bot else "user"
        prefix = f"{author}:" if not is_bot else ""
        content = f"{prefix} {text}".strip() if prefix else text
        self._history.append({"role": role, "content": content})

    def _context_since_last_turn(self) -> list[dict[str, str]]:
        """Сообщения с последнего хода бота (или последние 50, если ещё не ходил)."""
        if not self._history:
            return self._history
        last_bot = None
        for i in range(len(self._history) - 1, -1, -1):
            if self._history[i]["role"] == "assistant":
                last_bot = i
                break
        if last_bot is None:
            return self._history[-50:]
        return self._history[last_bot + 1 :]

    async def run_turn(self, system_prompt: str) -> str:
        """Формирует контекст, вызывает модель и возвращает текст ответа."""
        context = self._context_since_last_turn()
        messages: list[dict[str, str]] = [
            {"role": "system", "content": system_prompt}
        ]
        messages.extend(context)

        completion = await self._client.chat.completions.create(
            model=self.settings.llm_model,
            messages=messages,  # type: ignore[arg-type]
            temperature=0.7,
            max_tokens=500,
        )
        text = completion.choices[0].message.content or ""
        self._history.append({"role": "assistant", "content": text})
        return text

    async def embed(self, text: str) -> list[float]:
        """Эмбеддинг текста через модель embeddinggemma2."""
        resp = await self._client.embeddings.create(
            model=self.settings.llm_embedding_model,
            input=text,
        )
        return resp.data[0].embedding  # type: ignore[no-any-return]
