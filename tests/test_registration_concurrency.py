"""Two registrations with one email on real connections.

The shared `client` fixture runs on one connection, so it cannot show the race.
This test commits, and deletes its own User afterwards.
"""

import asyncio
from collections.abc import AsyncGenerator
from uuid import uuid4

import pytest
from argon2 import PasswordHasher
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import engine
from app.main import app
from app.models.user import User
from tests.locks import wait_until_blocked_by

# The surrounding spaces must survive: a password is stored as typed.
PASSWORDS = ["  first password  ", "  second password  "]


@pytest.fixture
async def email() -> AsyncGenerator[str, None]:
    email = f"race-{uuid4()}@example.com"

    try:
        yield email
    finally:
        async with AsyncSession(engine) as session, session.begin():
            await session.execute(delete(User).where(User.email == email))


@pytest.mark.anyio
async def test_simultaneous_registrations_create_one_user(email: str):
    async with (
        AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as client,
        asyncio.timeout(20),
        AsyncSession(engine) as blocker,
        asyncio.TaskGroup() as tasks,
    ):
        # The lock allows reads but not inserts. Both requests get as far as
        # they can before either stores a User, and then really compete.
        await blocker.execute(text("LOCK TABLE users IN SHARE MODE"))
        blocker_pid = await blocker.scalar(select(func.pg_backend_pid()))
        assert blocker_pid is not None

        requests = [
            tasks.create_task(
                client.post(
                    "/api/v1/auth/register",
                    json={"email": email, "password": password},
                )
            )
            for password in PASSWORDS
        ]
        await wait_until_blocked_by(blocker_pid, sessions=2)
        await blocker.rollback()

        responses = [await request for request in requests]

    assert sorted(response.status_code for response in responses) == [201, 409]
    winner = next(i for i, r in enumerate(responses) if r.status_code == 201)

    async with AsyncSession(engine) as session:
        [user] = await session.scalars(select(User).where(User.email == email))
    assert str(user.id) == responses[winner].json()["id"]
    assert user.password_hash.startswith("$argon2id$")
    assert PasswordHasher().verify(user.password_hash, PASSWORDS[winner])
