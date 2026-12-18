from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from matrixapi.core.config import Settings, get_settings
from matrixapi.db.models import Account


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Сессия БД на один запрос. Закрывается автоматически."""
    async with request.app.state.session_factory() as session:
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]


def get_settings_dep() -> Settings:
    return get_settings()


SettingsDep = Annotated[Settings, Depends(get_settings_dep)]


async def get_optional_account(request: Request, session: SessionDep) -> Account | None:
    """Аккаунт из cookie-сессии или None. Кладёт его в request.state для шаблонов."""
    account: Account | None = None
    account_id = request.session.get("account_id")
    if isinstance(account_id, int):
        account = await session.get(Account, account_id)
        if account is None:
            request.session.pop("account_id", None)
    request.state.account = account
    return account


OptionalAccount = Annotated[Account | None, Depends(get_optional_account)]


async def require_account(account: OptionalAccount) -> Account:
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_303_SEE_OTHER,
            headers={"Location": "/login"},
        )
    return account


CurrentAccount = Annotated[Account, Depends(require_account)]
