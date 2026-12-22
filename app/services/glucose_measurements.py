from collections.abc import Sequence
from uuid import UUID

from app.models.glucose_measurement import GlucoseMeasurement
from app.repositories.dataset import DatasetRepository
from app.repositories.glucose_measurement import (
    GlucoseMeasurementRepository,
    NewGlucoseMeasurement,
)
from app.services.datasets import get_owned_dataset
from app.services.errors import (
    MeasurementConflict,
    MeasurementConflictError,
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
        *,
        dataset_id: UUID,
        user_id: UUID,
        measurement: NewGlucoseMeasurement,
    ) -> GlucoseMeasurement:
        async with self.repository.session.begin():
            await get_owned_dataset(
                self.dataset_repository,
                dataset_id=dataset_id,
                user_id=user_id,
            )

            stored = await self.repository.create(
                dataset_id=dataset_id,
                measurement=measurement,
            )
            self._ensure_no_conflicts([measurement], [stored])

        return stored

    async def create_measurements(
        self,
        *,
        dataset_id: UUID,
        user_id: UUID,
        measurements: Sequence[NewGlucoseMeasurement],
    ) -> list[GlucoseMeasurement]:
        # Single transaction boundary for the whole batch: the Dataset check,
        # every insert and the conflict check commit or roll back together.
        async with self.repository.session.begin():
            await get_owned_dataset(
                self.dataset_repository,
                dataset_id=dataset_id,
                user_id=user_id,
            )

            stored = await self.repository.create_many(
                dataset_id=dataset_id,
                measurements=measurements,
            )
            self._ensure_no_conflicts(measurements, stored)

        return stored

    async def get_measurements(
        self,
        *,
        dataset_id: UUID,
        user_id: UUID,
    ) -> list[GlucoseMeasurement]:
        await get_owned_dataset(
            self.dataset_repository,
            dataset_id=dataset_id,
            user_id=user_id,
        )

        return await self.repository.get_by_dataset(dataset_id)

    @staticmethod
    def _ensure_no_conflicts(
        measurements: Sequence[NewGlucoseMeasurement],
        stored: Sequence[GlucoseMeasurement],
    ) -> None:
        conflicts = [
            MeasurementConflict(
                index=index,
                measured_at=existing.measured_at,
                # Same scale as the stored value: 5.9 is reported as 5.90.
                value=measurement.value.quantize(existing.value),
                existing_value=existing.value,
            )
            for index, (measurement, existing) in enumerate(
                zip(measurements, stored, strict=True)
            )
            if measurement.value != existing.value
        ]

        if conflicts:
            raise MeasurementConflictError(conflicts)
