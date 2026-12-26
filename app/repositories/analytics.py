from datetime import datetime
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.glucose_measurement import GlucoseMeasurement


class AnalyticsRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_data_range(
        self, dataset_id: UUID
    ) -> tuple[datetime | None, datetime | None, int]:
        """Return the first and last measurement times and the count."""
        statement = select(
            func.min(GlucoseMeasurement.measured_at),
            func.max(GlucoseMeasurement.measured_at),
            func.count(),
        ).where(GlucoseMeasurement.dataset_id == dataset_id)

        first, last, count = (await self.session.execute(statement)).one()

        return first, last, count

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

    async def get_measurements_for_time_in_range(
        self,
        dataset_id: UUID,
        start: datetime,
        end: datetime,
    ) -> list[GlucoseMeasurement]:
        previous_measurement_at = (
            select(func.max(GlucoseMeasurement.measured_at))
            .where(
                GlucoseMeasurement.dataset_id == dataset_id,
                GlucoseMeasurement.measured_at < start,
            )
            .scalar_subquery()
        )

        statement = (
            select(GlucoseMeasurement)
            .where(
                GlucoseMeasurement.dataset_id == dataset_id,
                or_(
                    GlucoseMeasurement.measured_at == previous_measurement_at,
                    (
                        (GlucoseMeasurement.measured_at >= start)
                        & (GlucoseMeasurement.measured_at < end)
                    ),
                ),
            )
            .order_by(GlucoseMeasurement.measured_at)
        )

        result = await self.session.execute(statement)

        return list(result.scalars().all())
