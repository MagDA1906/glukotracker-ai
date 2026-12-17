from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_session
from app.repositories.dataset import DatasetRepository
from app.repositories.glucose_measurement import (
    GlucoseMeasurementRepository,
)
from app.services.datasets import DatasetService
from app.services.glucose_measurements import GlucoseMeasurementService


def get_dataset_repository(
    session: AsyncSession = Depends(get_session),
) -> DatasetRepository:
    return DatasetRepository(session)


def get_dataset_service(
    repository: DatasetRepository = Depends(get_dataset_repository),
) -> DatasetService:
    return DatasetService(repository)


def get_glucose_measurement_repository(
    session: AsyncSession = Depends(get_session),
) -> GlucoseMeasurementRepository:
    return GlucoseMeasurementRepository(session)


def get_glucose_measurement_service(
    repository: GlucoseMeasurementRepository = Depends(
        get_glucose_measurement_repository,
    ),
    dataset_repository: DatasetRepository = Depends(
        get_dataset_repository,
    ),
) -> GlucoseMeasurementService:
    return GlucoseMeasurementService(
        repository=repository,
        dataset_repository=dataset_repository,
    )