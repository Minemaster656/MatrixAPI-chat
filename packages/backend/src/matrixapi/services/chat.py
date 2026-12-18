"""Чат: нормализация сообщений, запись, история."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from matrixapi.db.models import Account, Message


class ChatError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def normalize_comment(text: str, max_length: int) -> str:
    """Нон-РП комментарий: снимает ``//``, не участвует в очерёдности ходов."""
    text = (text or "").strip()
    if text.startswith("//"):
        text = text[2:].strip()
    if not text:
        raise ChatError("empty", "Пустой комментарий")
    if len(text) > max_length:
        raise ChatError(
            "too_long", f"Слишком длинный комментарий (максимум {max_length})"
        )
    return text


def normalize_outgoing(text: str, max_length: int) -> tuple[str, str]:
    """Определяет kind и чистит текст.

    - пустое / слишком длинное → ChatError;
    - ``//...`` → comment, префикс снимается, ход не расходуется;
    - текст целиком в *звёздочках* → emote, звёздочки снимаются;
    - остальное → say; инлайн `*...*` остаётся в тексте (markdown сам сделает курсив).
    """
    text = (text or "").strip()
    if text.startswith("//"):
        return "comment", normalize_comment(text, max_length)
    if not text:
        raise ChatError("empty", "Пустое сообщение")
    if len(text) > max_length:
        raise ChatError(
            "too_long", f"Слишком длинное сообщение (максимум {max_length})"
        )
    is_wrapped = (
        len(text) > 2
        and text.startswith("*")
        and text.endswith("*")
        and not text.startswith("**")
        and not text.endswith("**")
    )
    if is_wrapped:
        inner = text[1:-1].strip()
        if inner:
            return "emote", inner
    return "say", text


async def create_message(
    session: AsyncSession,
    *,
    location_id: int,
    author: Account | None,
    kind: str,
    text: str,
) -> Message:
    message = Message(
        location_id=location_id,
        author_id=author.id if author is not None else None,
        kind=kind,
        text=text,
    )
    session.add(message)
    await session.commit()
    await session.refresh(message)
    return message


async def system_message(
    session: AsyncSession, *, location_id: int, text: str
) -> Message:
    return await create_message(
        session, location_id=location_id, author=None, kind="system", text=text
    )


async def recent_messages(
    session: AsyncSession,
    *,
    location_id: int,
    limit: int = 50,
    before: int | None = None,
) -> tuple[list[Message], bool]:
    """Последние сообщения локации в хронологическом порядке + флаг «есть ещё»."""
    query = select(Message).where(Message.location_id == location_id)
    if before is not None:
        query = query.where(Message.id < before)
    query = query.order_by(Message.id.desc()).limit(limit + 1)

    rows = list((await session.scalars(query)).all())
    has_more = len(rows) > limit
    rows = rows[:limit]
    rows.reverse()
    return rows, has_more
