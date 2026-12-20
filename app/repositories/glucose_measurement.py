
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.glucose_measurement import GlucoseMeasurement


@dataclass(frozen=True)
class NewGlucoseMeasurement:
    measured_at: datetime
    value: Decimal


class GlucoseMeasurementRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(
        self,
        dataset_id: UUID,
        measured_at: datetime,
        value: Decimal,
    ) -> GlucoseMeasurement:
        measurement = GlucoseMeasurement(
            dataset_id=dataset_id,
            measured_at=measured_at,
            value=value,
        )

        self.session.add(measurement)
        await self.session.flush()

        return measurement

    async def create_many(
        self,
        dataset_id: UUID,
        measurements: Sequence[NewGlucoseMeasurement],
    ) -> list[GlucoseMeasurement]:
        created = [
            GlucoseMeasurement(
                dataset_id=dataset_id,
                measured_at=measurement.measured_at,
                value=measurement.value,
            )
            for measurement in measurements
        ]

        self.session.add_all(created)
        await self.session.flush()

        # Reload stored values so results match the database representation
        # (e.g. Numeric(5, 2) scale), like the single create does.
        for measurement in created:
            await self.session.refresh(measurement)

        return created

    async def get_by_dataset(
        self,
        dataset_id: UUID,
    ) -> list[GlucoseMeasurement]:
        statement = (
            select(GlucoseMeasurement)
            .where(GlucoseMeasurement.dataset_id == dataset_id)
            .order_by(GlucoseMeasurement.measured_at)
        )

        result = await self.session.execute(statement)

        return list(result.scalars().all())
