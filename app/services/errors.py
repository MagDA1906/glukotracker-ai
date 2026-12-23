from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


class DatasetNotFoundError(Exception):
    def __init__(self) -> None:
        super().__init__("Dataset not found")


class EmailAlreadyRegisteredError(Exception):
    def __init__(self) -> None:
        super().__init__("Email is already registered")


class InvalidCredentialsError(Exception):
    def __init__(self) -> None:
        super().__init__("Invalid email or password")


class InvalidAccessTokenError(Exception):
    def __init__(self) -> None:
        super().__init__("Not authenticated")


@dataclass(frozen=True)
class MeasurementConflict:
    index: int
    measured_at: datetime
    value: Decimal
    existing_value: Decimal


class MeasurementConflictError(Exception):
    def __init__(self, conflicts: Sequence[MeasurementConflict]) -> None:
        super().__init__("Measurement conflicts with an existing value")
        self.conflicts = conflicts
