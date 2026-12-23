"""Database rule: a User who owns Datasets cannot be deleted."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import engine
from app.models.dataset import Dataset
from app.models.glucose_measurement import GlucoseMeasurement
from app.models.user import User


@pytest.mark.anyio
async def test_user_can_be_deleted_only_without_datasets():
    # Closing the session rolls everything back.
    async with AsyncSession(engine) as session:
        user = User(email="owner@example.com", password_hash="not a real hash")
        session.add(user)
        await session.flush()
        dataset = Dataset(name="Owned", user_id=user.id)
        session.add(dataset)
        await session.flush()
        session.add(
            GlucoseMeasurement(
                dataset_id=dataset.id,
                measured_at=datetime(2026, 12, 20, 8, 0, tzinfo=UTC),
                value=Decimal("5.40"),
            )
        )
        await session.flush()

        user_id, dataset_id = user.id, dataset.id
        delete_user = delete(User).where(User.id == user_id)
        delete_dataset = delete(Dataset).where(Dataset.id == dataset_id)

        async def stored_rows() -> tuple[int | None, int | None, int | None]:
            return (
                await session.scalar(
                    select(func.count()).select_from(User).where(User.id == user_id)
                ),
                await session.scalar(
                    select(func.count())
                    .select_from(Dataset)
                    .where(Dataset.id == dataset_id)
                ),
                await session.scalar(
                    select(func.count())
                    .select_from(GlucoseMeasurement)
                    .where(GlucoseMeasurement.dataset_id == dataset_id)
                ),
            )

        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(delete_user)
        assert await stored_rows() == (1, 1, 1)

        await session.execute(delete_dataset)
        await session.execute(delete_user)
        assert await stored_rows() == (0, 0, 0)
