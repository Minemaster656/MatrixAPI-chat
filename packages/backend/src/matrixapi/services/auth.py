"""Аккаунты: валидация, регистрация, вход, смена пароля."""

import re

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from matrixapi.core.security import (
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    hash_password,
    verify_password,
)
from matrixapi.db.models import Account
from matrixapi.services.world import World

HANDLE_RE = re.compile(r"^[a-z0-9_]{3,32}$")
HEX_COLOR_RE = re.compile(r"^#[0-9a-f]{6}$")
DISPLAY_NAME_MAX = 64
BIO_MAX = 500


class AccountError(ValueError):
    """Ошибка валидации или бизнес-правила; текст показывается пользователю."""


def normalize_handle(raw: str) -> str:
    return raw.strip().lower()


def validate_handle(handle: str) -> None:
    if not HANDLE_RE.match(handle):
        raise AccountError("Логин: 3–32 символа, латиница, цифры и _")


def validate_display_name(value: str) -> str:
    value = value.strip()
    if not value:
        raise AccountError("Имя персонажа не может быть пустым")
    if len(value) > DISPLAY_NAME_MAX:
        raise AccountError(f"Имя персонажа: не длиннее {DISPLAY_NAME_MAX} символов")
    return value


def validate_bio(value: str) -> str:
    value = value.strip()
    if len(value) > BIO_MAX:
        raise AccountError(f"Описание профиля: не длиннее {BIO_MAX} символов")
    return value


def validate_accent_color(value: str) -> str:
    value = value.strip().lower()
    if not HEX_COLOR_RE.match(value):
        raise AccountError("Акцентный цвет должен быть в формате #rrggbb")
    return value


def validate_password(password: str) -> None:
    if len(password) < PASSWORD_MIN_LENGTH:
        raise AccountError(f"Пароль: минимум {PASSWORD_MIN_LENGTH} символов")
    if len(password) > PASSWORD_MAX_LENGTH:
        raise AccountError(f"Пароль: максимум {PASSWORD_MAX_LENGTH} символов")


async def register_human(
    session: AsyncSession,
    *,
    handle: str,
    display_name: str,
    password: str,
    password_repeat: str,
    world: World,
    spawn_location: str = "square",
    accent_color: str = "#533483",
) -> Account:
    handle = normalize_handle(handle)
    validate_handle(handle)
    display_name = validate_display_name(display_name)
    validate_password(password)
    if password != password_repeat:
        raise AccountError("Пароли не совпадают")
    accent_color = validate_accent_color(accent_color)
    if world.get(spawn_location) is None:
        raise AccountError("Стартовая локация не найдена")

    exists = await session.scalar(select(Account.id).where(Account.handle == handle))
    if exists is not None:
        raise AccountError("Логин уже занят")

    account = Account(
        kind="human",
        handle=handle,
        display_name=display_name,
        bio="",
        accent_color=accent_color,
        password_hash=hash_password(password),
        current_location_slug=spawn_location,
    )
    session.add(account)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise AccountError("Логин уже занят") from exc
    await session.refresh(account)
    return account


async def authenticate(
    session: AsyncSession, handle: str, password: str
) -> Account | None:
    """Проверяет логин/пароль человека. Боты войти по паролю не могут."""
    account = await session.scalar(
        select(Account).where(
            Account.handle == normalize_handle(handle),
            Account.kind == "human",
        )
    )
    if account is None or not account.password_hash:
        return None
    if not verify_password(password, account.password_hash):
        return None
    return account


async def get_account(
    session: AsyncSession,
    *,
    account_id: int | None = None,
    handle: str | None = None,
) -> Account | None:
    """Ищет аккаунт по id или handle. Возвращает только публичные поля через account_public."""
    if account_id is not None and not isinstance(account_id, bool):
        return await session.get(Account, account_id)
    if isinstance(handle, str) and handle.strip():
        return await session.scalar(
            select(Account).where(Account.handle == normalize_handle(handle))
        )
    return None


async def change_password(
    session: AsyncSession,
    account: Account,
    *,
    current_password: str,
    new_password: str,
    new_password_repeat: str,
) -> None:
    if not account.password_hash or not verify_password(
        current_password, account.password_hash
    ):
        raise AccountError("Текущий пароль неверный")
    validate_password(new_password)
    if new_password != new_password_repeat:
        raise AccountError("Новые пароли не совпадают")
    account.password_hash = hash_password(new_password)
    await session.commit()
