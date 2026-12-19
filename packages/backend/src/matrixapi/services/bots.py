"""Аккаунты ботов: создание, токены, поиск по токену, удаление."""

import hashlib
import secrets

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from matrixapi.db.models import Account
from matrixapi.services.auth import (
    AccountError,
    normalize_handle,
    validate_accent_color,
    validate_display_name,
    validate_handle,
)
from matrixapi.services.world import World

TOKEN_PREFIX = "mtx_"
TOKEN_BYTES = 32


def generate_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(TOKEN_BYTES)


def hash_token(token: str) -> str:
    """В БД хранится только SHA-256 токена: сам токен показывается один раз."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def create_bot(
    session: AsyncSession,
    developer: Account,
    *,
    handle: str,
    display_name: str,
    accent_color: str = "#533483",
    world: World,
    spawn_location: str = "square",
    avatar_path: str | None = None,
) -> tuple[Account, str]:
    """Создаёт бота от имени человека. Возвращает (аккаунт бота, токен)."""
    if developer.is_bot:
        raise AccountError("Только человек может создавать ботов")

    handle = normalize_handle(handle)
    validate_handle(handle)
    display_name = validate_display_name(display_name)
    accent_color = validate_accent_color(accent_color)
    if world.get(spawn_location) is None:
        raise AccountError("Стартовая локация не найдена")

    exists = await session.scalar(select(Account.id).where(Account.handle == handle))
    if exists is not None:
        raise AccountError("Логин уже занят")

    token = generate_token()
    bot = Account(
        kind="bot",
        handle=handle,
        display_name=display_name,
        bio="",
        accent_color=accent_color,
        password_hash=None,
        developer_id=developer.id,
        token_hash=hash_token(token),
        current_location_slug=spawn_location,
        avatar_path=avatar_path,
    )
    session.add(bot)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise AccountError("Логин уже занят") from exc
    await session.refresh(bot)
    return bot, token


async def list_bots(session: AsyncSession, developer_id: int) -> list[Account]:
    result = await session.scalars(
        select(Account)
        .where(Account.kind == "bot", Account.developer_id == developer_id)
        .order_by(Account.id)
    )
    return list(result)


async def get_bot_for_developer(
    session: AsyncSession, bot_id: int, developer_id: int
) -> Account | None:
    return await session.scalar(
        select(Account).where(
            Account.id == bot_id,
            Account.kind == "bot",
            Account.developer_id == developer_id,
        )
    )


async def regenerate_token(session: AsyncSession, bot: Account) -> str:
    token = generate_token()
    bot.token_hash = hash_token(token)
    await session.commit()
    return token


async def delete_bot(session: AsyncSession, bot: Account) -> None:
    await session.delete(bot)
    await session.commit()


async def authenticate_token(session: AsyncSession, token: str) -> Account | None:
    """Ищет бота по токену. Люди и неверные токены — None."""
    if not token.startswith(TOKEN_PREFIX):
        return None
    return await session.scalar(
        select(Account).where(
            Account.kind == "bot",
            Account.token_hash == hash_token(token),
        )
    )
