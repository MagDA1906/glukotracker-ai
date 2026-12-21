import os
from collections.abc import AsyncGenerator

from tests.database_guard import TEST_DATABASE, ensure_test_database

# The engine is created at import time, so this must run before importing it.
os.environ["DB_NAME"] = TEST_DATABASE

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import engine
from app.database.session import get_session
from app.main import app

ensure_test_database(engine.url)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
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
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://test",
            ) as test_client:
                yield test_client
        finally:
            app.dependency_overrides.pop(get_session, None)
            await transaction.rollback()
