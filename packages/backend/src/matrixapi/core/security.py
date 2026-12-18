"""Пароли, CSRF и сессии."""

import hmac
import secrets

from fastapi import HTTPException, Request, status
from pwdlib import PasswordHash

PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128

_password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hash.verify(password, password_hash)
    except Exception:
        return False


def get_csrf_token(request: Request) -> str:
    """CSRF-токен текущей сессии (создаёт при отсутствии)."""
    token = request.session.get("csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        request.session["csrf"] = token
    return token


def verify_csrf(request: Request, token: str | None) -> None:
    expected = request.session.get("csrf")
    if not expected or not token or not hmac.compare_digest(str(expected), str(token)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Неверный CSRF-токен",
        )


def rotate_session(request: Request, account_id: int) -> None:
    """Новая сессия после логина — защита от fixation."""
    request.session.clear()
    request.session["account_id"] = account_id
    request.session["csrf"] = secrets.token_urlsafe(32)
