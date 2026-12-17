from decimal import Decimal

from pydantic import BaseModel


class GlucoseStatisticsResponse(BaseModel):
    mean: Decimal | None
    minimum: Decimal | None
    maximum: Decimal | None
    count: int