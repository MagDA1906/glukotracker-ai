from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from app.repositories.analytics import AnalyticsRepository
from app.repositories.dataset import DatasetRepository
from app.services.analytics.statistics import (
    GlucoseStatistics,
    calculate_statistics,
)
from app.services.analytics.time_in_range import (
    TimeInRangeStatistics,
    calculate_time_in_range,
)
from app.services.errors import DatasetNotFoundError


class AnalyticsService:
    def __init__(
        self,
        repository: AnalyticsRepository,
        dataset_repository: DatasetRepository,
    ):
        self.repository = repository
        self.dataset_repository = dataset_repository

    async def get_statistics(
        self,
        dataset_id: UUID,
        start: datetime,
        end: datetime,
    ) -> GlucoseStatistics:
        dataset = await self.dataset_repository.get_by_id(dataset_id)

        if dataset is None:
            raise DatasetNotFoundError

        measurements = await self.repository.get_values(
            dataset_id=dataset_id,
            start=start,
            end=end,
        )

        values = [measurement.value for measurement in measurements]

        return calculate_statistics(values)

    async def get_time_in_range(
        self,
        dataset_id: UUID,
        start: datetime,
        end: datetime,
        lower_bound: Decimal,
        upper_bound: Decimal,
        max_gap: timedelta = timedelta(minutes=15),
    ) -> TimeInRangeStatistics:
        dataset = await self.dataset_repository.get_by_id(dataset_id)

        if dataset is None:
            raise DatasetNotFoundError

        measurements = (
            await self.repository.get_measurements_for_time_in_range(
                dataset_id=dataset_id,
                start=start,
                end=end,
            )
        )

        values = [
            (measurement.measured_at, measurement.value)
            for measurement in measurements
        ]

        return calculate_time_in_range(
            measurements=values,
            start=start,
            end=end,
            lower_bound=lower_bound,
            upper_bound=upper_bound,
            max_gap=max_gap,
        )