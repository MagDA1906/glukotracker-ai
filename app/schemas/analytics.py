from datetime import timedelta
from decimal import Decimal

from pydantic import BaseModel


class GlucoseStatisticsResponse(BaseModel):
    mean: Decimal | None
    minimum: Decimal | None
    maximum: Decimal | None
    count: int


class TimeInRangeResponse(BaseModel):
    in_range_duration: timedelta
    below_range_duration: timedelta
    above_range_duration: timedelta
    valid_duration: timedelta
    tir_percentage: Decimal | None
