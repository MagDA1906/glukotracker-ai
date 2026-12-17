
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
