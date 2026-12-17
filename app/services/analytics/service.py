from datetime import datetime
from uuid import UUID

from app.repositories.analytics import AnalyticsRepository
from app.repositories.dataset import DatasetRepository
from app.services.analytics.statistics import (
    GlucoseStatistics,
    calculate_statistics,
)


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
            raise ValueError("Dataset not found")

        measurements = await self.repository.get_values(
            dataset_id=dataset_id,
            start=start,
            end=end,
        )

        values = [measurement.value for measurement in measurements]

        return calculate_statistics(values)