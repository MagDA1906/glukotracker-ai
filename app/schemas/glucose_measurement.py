
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class GlucoseMeasurementCreate(BaseModel):
    measured_at: datetime
    value: Decimal = Field(gt=0, max_digits=5, decimal_places=2)


class GlucoseMeasurementResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    dataset_id: UUID
    measured_at: datetime
    value: Decimal
    created_at: datetime


MAX_BULK_MEASUREMENTS = 2000


class GlucoseMeasurementBulkCreate(BaseModel):
    measurements: list[GlucoseMeasurementCreate] = Field(
        min_length=1,
        max_length=MAX_BULK_MEASUREMENTS,
    )


class GlucoseMeasurementBulkResponse(BaseModel):
    measurements: list[GlucoseMeasurementResponse]


class MeasurementConflictItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    measured_at: datetime
    value: Decimal
    existing_value: Decimal


class BulkMeasurementConflictItem(MeasurementConflictItem):
    index: int


class MeasurementConflictResponse(BaseModel):
    detail: str
    conflicts: list[MeasurementConflictItem]


class BulkMeasurementConflictResponse(BaseModel):
    detail: str
    conflicts: list[BulkMeasurementConflictItem]
