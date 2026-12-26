from fastapi import Depends, HTTPException, status  # noqa: I001
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.config import (
    ASSISTANT_DEADLINE_SECONDS,
    JWT_SECRET,
    OLLAMA_BASE_URL,
    OLLAMA_MODEL,
    OLLAMA_THINKING,
)
from app.database.session import get_session
from app.llm.ollama import OllamaProvider
from app.llm.provider import LLMProvider
from app.models.user import User
from app.repositories.dataset import DatasetRepository
from app.repositories.glucose_measurement import (
    GlucoseMeasurementRepository,
)
from app.repositories.analytics import AnalyticsRepository
from app.repositories.user import UserRepository

from app.services.analytics.service import AnalyticsService
from app.services.assistant.service import AssistantService
from app.services.auth import AuthService
from app.services.datasets import DatasetService
from app.services.errors import InvalidAccessTokenError
from app.services.glucose_measurements import GlucoseMeasurementService
from app.services.tokens import AccessTokens

# Without auto_error, a missing token gets the same 401 as an invalid one.
bearer_token = HTTPBearer(bearerFormat="JWT", auto_error=False)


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


def get_llm_provider() -> LLMProvider:
    return OllamaProvider(
        base_url=OLLAMA_BASE_URL,
        model=OLLAMA_MODEL,
        thinking=OLLAMA_THINKING,
    )


def get_assistant_deadline() -> float:
    return ASSISTANT_DEADLINE_SECONDS


def get_assistant_service(
    session: AsyncSession = Depends(get_session),
    analytics: AnalyticsService = Depends(get_analytics_service),
    provider: LLMProvider = Depends(get_llm_provider),
    deadline: float = Depends(get_assistant_deadline),
) -> AssistantService:
    return AssistantService(
        session=session, analytics=analytics, provider=provider, deadline=deadline
    )


def get_user_repository(
    session: AsyncSession = Depends(get_session),
) -> UserRepository:
    return UserRepository(session)


def get_access_tokens() -> AccessTokens:
    return AccessTokens(JWT_SECRET)


def get_auth_service(
    repository: UserRepository = Depends(get_user_repository),
    tokens: AccessTokens = Depends(get_access_tokens),
) -> AuthService:
    return AuthService(repository=repository, tokens=tokens)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_token),
    service: AuthService = Depends(get_auth_service),
) -> User:
    try:
        if credentials is None:
            raise InvalidAccessTokenError

        return await service.get_user_by_token(credentials.credentials)
    except InvalidAccessTokenError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(error),
            headers={"WWW-Authenticate": "Bearer"},
        ) from error
