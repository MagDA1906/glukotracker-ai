"""Races between two real connections.

The shared `client` fixture runs on one connection, so it cannot show them.
These tests commit, and delete their own rows afterwards.
"""

import asyncio
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from httpx import Response
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import engine
from app.models.dataset import Dataset
from app.models.glucose_measurement import GlucoseMeasurement
from app.models.user import User
from tests.locks import wait_until_blocked_by
from tests.users import api_client, insert_user

MOMENT = datetime(2026, 12, 20, 8, 0, tzinfo=UTC)


@pytest.fixture
async def committed_user_id() -> AsyncGenerator[UUID, None]:
    async with engine.begin() as connection:
        user_id = await insert_user(connection)

    try:
        yield user_id
    finally:
        async with engine.begin() as connection:
            await connection.execute(delete(User).where(User.id == user_id))


@pytest.fixture
async def committed_dataset_id(committed_user_id: UUID) -> AsyncGenerator[UUID, None]:
    async with AsyncSession(engine) as session:
        dataset = Dataset(name="Concurrency test", user_id=committed_user_id)
        session.add(dataset)
        await session.flush()
        dataset_id = dataset.id
        await session.commit()

    try:
        yield dataset_id
    finally:
        async with AsyncSession(engine) as session, session.begin():
            await session.execute(delete(Dataset).where(Dataset.id == dataset_id))


async def post_while_moment_is_being_stored(
    user_id: UUID,
    dataset_id: UUID,
    *,
    first_value: str,
    second_value: str,
) -> Response:
    async with (
        api_client(user_id) as client,
        asyncio.timeout(20),
        AsyncSession(engine) as first,
        asyncio.TaskGroup() as tasks,
    ):
        first.add(
            GlucoseMeasurement(
                dataset_id=dataset_id,
                measured_at=MOMENT,
                value=Decimal(first_value),
            )
        )
        await first.flush()
        first_pid = await first.scalar(select(func.pg_backend_pid()))
        assert first_pid is not None

        second = tasks.create_task(
            client.post(
                f"/api/v1/datasets/{dataset_id}/measurements/bulk",
                json={
                    "measurements": [
                        {
                            "measured_at": MOMENT.isoformat(),
                            "value": second_value,
                        },
                    ],
                },
            )
        )
        await wait_until_blocked_by(first_pid)
        await first.commit()

        return await second


async def stored_measurements(dataset_id: UUID) -> list[GlucoseMeasurement]:
    async with AsyncSession(engine) as session:
        result = await session.scalars(
            select(GlucoseMeasurement).where(
                GlucoseMeasurement.dataset_id == dataset_id
            )
        )
        return list(result)


@pytest.mark.anyio
async def test_concurrent_different_value_is_a_conflict(
    committed_user_id: UUID, committed_dataset_id: UUID
):
    response = await post_while_moment_is_being_stored(
        committed_user_id, committed_dataset_id, first_value="5.40", second_value="5.90"
    )

    assert response.status_code == 409
    assert response.json()["conflicts"][0]["existing_value"] == "5.40"
    [stored] = await stored_measurements(committed_dataset_id)
    assert stored.value == Decimal("5.40")


@pytest.mark.anyio
async def test_concurrent_equal_value_succeeds(
    committed_user_id: UUID, committed_dataset_id: UUID
):
    response = await post_while_moment_is_being_stored(
        committed_user_id, committed_dataset_id, first_value="5.40", second_value="5.40"
    )

    assert response.status_code == 201
    [returned] = response.json()["measurements"]
    [stored] = await stored_measurements(committed_dataset_id)
    assert returned["id"] == str(stored.id)
    assert returned["value"] == "5.40"
