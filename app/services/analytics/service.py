from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from app.repositories.analytics import AnalyticsRepository
from app.repositories.dataset import DatasetRepository
from app.services.analytics.data_range import DataRange
from app.services.analytics.statistics import (
    GlucoseStatistics,
    calculate_statistics,
)
from app.services.analytics.time_in_range import (
    DEFAULT_MAX_GAP,
    TimeInRangeStatistics,
    calculate_time_in_range,
    validate_time_in_range_parameters,
)
from app.services.datasets import get_owned_dataset


class AnalyticsService:
    def __init__(
        self,
        repository: AnalyticsRepository,
        dataset_repository: DatasetRepository,
    ):
        self.repository = repository
        self.dataset_repository = dataset_repository

    async def get_data_range(self, *, dataset_id: UUID, user_id: UUID) -> DataRange:
        await get_owned_dataset(
            self.dataset_repository,
            dataset_id=dataset_id,
            user_id=user_id,
        )

        first, last, count = await self.repository.get_data_range(dataset_id)

        return DataRange(
            first_measurement_at=first,
            last_measurement_at=last,
            measurement_count=count,
        )

    async def get_statistics(
        self,
        *,
        dataset_id: UUID,
        user_id: UUID,
        start: datetime,
        end: datetime,
    ) -> GlucoseStatistics:
        await get_owned_dataset(
            self.dataset_repository,
            dataset_id=dataset_id,
            user_id=user_id,
        )

        measurements = await self.repository.get_values(
            dataset_id=dataset_id,
            start=start,
            end=end,
        )

        values = [measurement.value for measurement in measurements]

        return calculate_statistics(values)

    async def get_time_in_range(
        self,
        *,
        dataset_id: UUID,
        user_id: UUID,
        start: datetime,
        end: datetime,
        lower_bound: Decimal,
        upper_bound: Decimal,
        max_gap: timedelta = DEFAULT_MAX_GAP,
    ) -> TimeInRangeStatistics:
        # Invalid parameters are reported before a missing Dataset.
        validate_time_in_range_parameters(
            start=start,
            end=end,
            lower_bound=lower_bound,
            upper_bound=upper_bound,
            max_gap=max_gap,
        )

        await get_owned_dataset(
            self.dataset_repository,
            dataset_id=dataset_id,
            user_id=user_id,
        )

        measurements = await self.repository.get_measurements_for_time_in_range(
            dataset_id=dataset_id,
            start=start,
            end=end,
        )

        values = [
            (measurement.measured_at, measurement.value) for measurement in measurements
        ]

        return calculate_time_in_range(
            measurements=values,
            start=start,
            end=end,
            lower_bound=lower_bound,
            upper_bound=upper_bound,
            max_gap=max_gap,
        )
