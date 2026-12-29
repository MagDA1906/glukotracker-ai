import logging
import os
import secrets
from collections.abc import AsyncGenerator, Callable, Generator
from datetime import datetime, tzinfo
from typing import Self

from tests.database_guard import TEST_DATABASE, ensure_test_database

# The engine is created at import time, so this must run before importing it.
os.environ["DB_NAME"] = TEST_DATABASE
# The API reads its secret at import time too. This one replaces any real secret.
os.environ["JWT_SECRET"] = secrets.token_urlsafe(64)

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.api.dependencies import get_assistant_deadline, get_llm_provider
from app.database.connection import engine
from app.database.session import get_session
from app.llm.provider import LLMProvider
from app.main import app
from tests.llm import UseDeadline, UseNow, UseProvider
from tests.users import api_client, insert_user

ensure_test_database(engine.url)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def connection() -> AsyncGenerator[AsyncConnection, None]:
    """The connection behind every client of a test, rolled back afterwards."""
    async with engine.connect() as connection:
        transaction = await connection.begin()

        async def override_get_session() -> AsyncGenerator[AsyncSession, None]:
            async with AsyncSession(
                bind=connection,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            ) as session:
                yield session

        app.dependency_overrides[get_session] = override_get_session

        try:
            yield connection
        finally:
            app.dependency_overrides.pop(get_session, None)
            await transaction.rollback()


@pytest.fixture
async def client(connection: AsyncConnection) -> AsyncGenerator[AsyncClient, None]:
    """A client authenticated as a User."""
    async with api_client(await insert_user(connection)) as test_client:
        yield test_client


@pytest.fixture
async def other_client(
    connection: AsyncConnection,
) -> AsyncGenerator[AsyncClient, None]:
    """A client authenticated as another User."""
    async with api_client(await insert_user(connection)) as test_client:
        yield test_client


@pytest.fixture
async def anonymous_client(
    connection: AsyncConnection,
) -> AsyncGenerator[AsyncClient, None]:
    """A client without a token."""
    async with api_client() as test_client:
        yield test_client


@pytest.fixture
def use_provider() -> Generator[UseProvider, None, None]:
    """Replaces the language model, usually with a scripted one."""

    def use[P: LLMProvider](provider: P) -> P:
        app.dependency_overrides[get_llm_provider] = lambda: provider
        return provider

    yield use
    app.dependency_overrides.pop(get_llm_provider, None)


@pytest.fixture
def use_deadline() -> Generator[UseDeadline, None, None]:
    """Replaces the time limit of a question."""

    def use(seconds: float) -> None:
        app.dependency_overrides[get_assistant_deadline] = lambda: seconds

    yield use
    app.dependency_overrides.pop(get_assistant_deadline, None)


@pytest.fixture
def use_now(monkeypatch: pytest.MonkeyPatch) -> UseNow:
    """Replaces the current time of the assistant, given in ISO format."""

    def use(now: str) -> None:
        class FixedDatetime(datetime):
            @classmethod
            def now(cls, tz: tzinfo | None = None) -> Self:
                return cls.fromisoformat(moment).astimezone(tz)

        moment = now
        monkeypatch.setattr("app.services.assistant.service.datetime", FixedDatetime)

    return use


@pytest.fixture
def logged(
    caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str]
) -> Callable[[], str]:
    """Everything logged or printed so far, in the most detailed mode."""
    caplog.set_level(logging.DEBUG)

    def read() -> str:
        output = capfd.readouterr()
        return caplog.text + output.out + output.err

    return read
