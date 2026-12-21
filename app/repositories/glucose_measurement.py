
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    DateTime,
    Integer,
    Numeric,
    Uuid,
    column,
    literal,
    select,
    values,
)
from sqlalchemy.dialects.postgresql import insert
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
        measurement: NewGlucoseMeasurement,
    ) -> GlucoseMeasurement:
        [stored] = await self.create_many(dataset_id, [measurement])

        return stored

    async def create_many(
        self,
        dataset_id: UUID,
        measurements: Sequence[NewGlucoseMeasurement],
    ) -> list[GlucoseMeasurement]:
        """Store measurements whose moment is free; never change stored ones.

        Returns the stored measurement for the moment of each given one, in the
        given order. Its value differs from the given value if the moment was
        already taken by another value.
        """
        ids = [uuid4() for _ in measurements]
        new = (
            values(
                column("position", Integer),
                column("id", Uuid(as_uuid=True)),
                column("measured_at", DateTime(timezone=True)),
                column("value", Numeric(5, 2)),
                name="new",
            )
            .data(
                [
                    (position, id_, measurement.measured_at, measurement.value)
                    for position, (id_, measurement) in enumerate(
                        zip(ids, measurements, strict=True)
                    )
                ]
            )
        )

        # Inserting in one global order keeps overlapping requests from
        # deadlocking; for a repeated moment the earlier measurement wins.
        insert_new = (
            insert(GlucoseMeasurement)
            .from_select(
                ["id", "dataset_id", "measured_at", "value"],
                select(
                    new.c.id,
                    literal(dataset_id, Uuid(as_uuid=True)),
                    new.c.measured_at,
                    new.c.value,
                ).order_by(new.c.measured_at, new.c.position),
            )
            .on_conflict_do_nothing(
                index_elements=[
                    GlucoseMeasurement.dataset_id,
                    GlucoseMeasurement.measured_at,
                ],
            )
            .returning(GlucoseMeasurement)
        )
        inserted = await self.session.scalars(insert_new)
        stored = {measurement.id: measurement for measurement in inserted}

        if len(stored) < len(ids):
            # Moments are matched by PostgreSQL, because naive and aware
            # datetimes cannot be compared in Python.
            taken = await self.session.execute(
                select(new.c.id, GlucoseMeasurement)
                .join(
                    GlucoseMeasurement,
                    GlucoseMeasurement.measured_at == new.c.measured_at,
                )
                .where(GlucoseMeasurement.dataset_id == dataset_id)
            )
            stored = {id_: measurement for id_, measurement in taken}

        return [stored[id_] for id_ in ids]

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
