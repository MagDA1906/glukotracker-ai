from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class DataRange:
    first_measurement_at: datetime | None
    last_measurement_at: datetime | None
    measurement_count: int
