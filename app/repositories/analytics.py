from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.glucose_measurement import GlucoseMeasurement


class AnalyticsRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_values(
        self,
        dataset_id: UUID,
        start: datetime,
        end: datetime,
    ) -> list[GlucoseMeasurement]:
        statement = (
            select(GlucoseMeasurement)
            .where(
                GlucoseMeasurement.dataset_id == dataset_id,
                GlucoseMeasurement.measured_at >= start,
                GlucoseMeasurement.measured_at < end,
            )
            .order_by(GlucoseMeasurement.measured_at)
        )

        result = await self.session.execute(statement)

        return list(result.scalars().all())