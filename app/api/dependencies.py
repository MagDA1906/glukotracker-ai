from fastapi import Depends  # noqa: I001
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_session
from app.repositories.dataset import DatasetRepository
from app.repositories.glucose_measurement import (
    GlucoseMeasurementRepository,
)
from app.repositories.analytics import AnalyticsRepository
from app.repositories.user import UserRepository

from app.services.analytics.service import AnalyticsService
from app.services.auth import AuthService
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


def get_analytics_repository(
    session: AsyncSession = Depends(get_session),
) -> AnalyticsRepository:
    return AnalyticsRepository(session)


def get_analytics_service(
    repository: AnalyticsRepository = Depends(get_analytics_repository),
    dataset_repository: DatasetRepository = Depends(
        get_dataset_repository,
    ),
) -> AnalyticsService:
    return AnalyticsService(
        repository=repository,
        dataset_repository=dataset_repository,
    )


def get_user_repository(
    session: AsyncSession = Depends(get_session),
) -> UserRepository:
    return UserRepository(session)


def get_auth_service(
    repository: UserRepository = Depends(get_user_repository),
) -> AuthService:
    return AuthService(repository)
