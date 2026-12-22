"""When the slow password work happens.

It must run outside a transaction, and also for an unknown email. HTTP responses
show neither, so these tests watch the calls and still do the real work.
"""

from collections.abc import AsyncGenerator

import pytest
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.api.config import JWT_SECRET
from app.repositories.user import UserRepository
from app.services import auth
from app.services.auth import AuthService
from app.services.errors import InvalidCredentialsError
from app.services.passwords import hash_password, verify_password
from app.services.tokens import AccessTokens

EMAIL = "ada@example.com"
PASSWORD = "correct horse battery"


@pytest.fixture
async def session(connection: AsyncConnection) -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSession(
        bind=connection,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    ) as session:
        yield session


@pytest.mark.anyio
async def test_passwords_are_processed_outside_a_transaction(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    work: list[tuple[str, bool]] = []

    async def watched_hash(password: str) -> str:
        work.append(("hash", session.in_transaction()))
        return await hash_password(password)

    async def watched_verify(password: str, password_hash: str | None) -> bool:
        work.append(("verify", session.in_transaction()))
        return await verify_password(password, password_hash)

    monkeypatch.setattr(auth, "hash_password", watched_hash)
    monkeypatch.setattr(auth, "verify_password", watched_verify)
    service = AuthService(UserRepository(session), AccessTokens(JWT_SECRET))

    await service.register(EMAIL, PASSWORD)
    await service.login(EMAIL, PASSWORD)
    with pytest.raises(InvalidCredentialsError):
        await service.login("unknown@example.com", PASSWORD)

    assert work == [("hash", False), ("verify", False), ("verify", False)]
