
from collections.abc import Sequence
from uuid import UUID

from app.models.glucose_measurement import GlucoseMeasurement
from app.repositories.dataset import DatasetRepository
from app.repositories.glucose_measurement import (
    GlucoseMeasurementRepository,
    NewGlucoseMeasurement,
)
from app.services.errors import (
    DatasetNotFoundError,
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
        dataset_id: UUID,
        measurement: NewGlucoseMeasurement,
    ) -> GlucoseMeasurement:
        async with self.repository.session.begin():
            await self._ensure_dataset_exists(dataset_id)

            created = await self.repository.create(
                dataset_id=dataset_id,
                measurement=measurement,
            )
            self._ensure_no_conflicts([measurement], [created])

        return created

    async def create_measurements(
        self,
        dataset_id: UUID,
        measurements: Sequence[NewGlucoseMeasurement],
    ) -> list[GlucoseMeasurement]:
        # Single transaction boundary for the whole batch: the Dataset check,
        # every insert and the conflict check commit or roll back together.
        async with self.repository.session.begin():
            await self._ensure_dataset_exists(dataset_id)

            created = await self.repository.create_many(
                dataset_id=dataset_id,
                measurements=measurements,
            )
            self._ensure_no_conflicts(measurements, created)

        return created

    async def get_measurements(
        self,
        dataset_id: UUID,
    ) -> list[GlucoseMeasurement]:
        await self._ensure_dataset_exists(dataset_id)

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

    async def _ensure_dataset_exists(self, dataset_id: UUID) -> None:
        dataset = await self.dataset_repository.get_by_id(dataset_id)

        if dataset is None:
            raise DatasetNotFoundError
