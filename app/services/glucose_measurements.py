
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from app.models.glucose_measurement import GlucoseMeasurement
from app.repositories.dataset import DatasetRepository
from app.repositories.glucose_measurement import (
    GlucoseMeasurementRepository,
    NewGlucoseMeasurement,
)


class GlucoseMeasurementService:
    def __init__(
        self,
        repository: GlucoseMeasurementRepository,
        dataset_repository: DatasetRepository,
    ):
        self.repository = repository
        self.dataset_repository = dataset_repository

    async def create_measurement(
        self,
        dataset_id: UUID,
        measured_at: datetime,
        value: Decimal,
    ) -> GlucoseMeasurement:
        async with self.repository.session.begin():
            dataset = await self.dataset_repository.get_by_id(dataset_id)

            if dataset is None:
                raise ValueError("Dataset not found")

            measurement = await self.repository.create(
                dataset_id=dataset_id,
                measured_at=measured_at,
                value=value,
            )

        await self.repository.session.refresh(measurement)

        return measurement

    async def create_measurements(
        self,
        dataset_id: UUID,
        measurements: Sequence[NewGlucoseMeasurement],
    ) -> list[GlucoseMeasurement]:
        # Single transaction boundary for the whole batch: the Dataset check
        # and every insert commit together or roll back together.
        async with self.repository.session.begin():
            dataset = await self.dataset_repository.get_by_id(dataset_id)

            if dataset is None:
                raise ValueError("Dataset not found")

            created = await self.repository.create_many(
                dataset_id=dataset_id,
                measurements=measurements,
            )

            # Reload stored values (e.g. Numeric(5, 2) scale) so the result
            # matches the database representation, as the single create does.
            for measurement in created:
                await self.repository.session.refresh(measurement)

        return created

    async def get_measurements(
        self,
        dataset_id: UUID,
    ) -> list[GlucoseMeasurement]:
        dataset = await self.dataset_repository.get_by_id(dataset_id)

        if dataset is None:
            raise ValueError("Dataset not found")
        
        return await self.repository.get_by_dataset(dataset_id)
