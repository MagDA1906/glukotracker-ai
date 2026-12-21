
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


def _build_entity(
    dataset_id: UUID,
    measurement: NewGlucoseMeasurement,
) -> GlucoseMeasurement:
    return GlucoseMeasurement(
        dataset_id=dataset_id,
        measured_at=measurement.measured_at,
        value=measurement.value,
    )


class GlucoseMeasurementRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(
        self,
        dataset_id: UUID,
        measurement: NewGlucoseMeasurement,
    ) -> GlucoseMeasurement:
        created = _build_entity(dataset_id, measurement)

        self.session.add(created)
        await self.session.flush()

        return created

    async def create_many(
        self,
        dataset_id: UUID,
        measurements: Sequence[NewGlucoseMeasurement],
    ) -> list[GlucoseMeasurement]:
        created = [
            _build_entity(dataset_id, measurement)
            for measurement in measurements
        ]

        self.session.add_all(created)
        await self.session.flush()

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
