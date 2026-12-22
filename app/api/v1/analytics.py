from datetime import datetime
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.dependencies import get_analytics_service, get_current_user
from app.models.user import User
from app.schemas.analytics import (
    GlucoseStatisticsResponse,
    TimeInRangeResponse,
)
from app.services.analytics.service import AnalyticsService
from app.services.errors import DatasetNotFoundError

router = APIRouter(
    prefix="/datasets/{dataset_id}/analytics",
    tags=["Analytics"],
    dependencies=[Depends(get_current_user)],
)


@router.get(
    "/statistics",
    response_model=GlucoseStatisticsResponse,
)
async def get_statistics(
    dataset_id: UUID,
    start: datetime,
    end: datetime,
    user: User = Depends(get_current_user),
    service: AnalyticsService = Depends(get_analytics_service),
):
    if start >= end:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Start must be earlier than end",
        )

    try:
        return await service.get_statistics(
            dataset_id=dataset_id,
            user_id=user.id,
            start=start,
            end=end,
        )
    except DatasetNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error


@router.get(
    "/time-in-range",
    response_model=TimeInRangeResponse,
)
async def get_time_in_range(
    dataset_id: UUID,
    start: datetime,
    end: datetime,
    lower_bound: Decimal,
    upper_bound: Decimal,
    user: User = Depends(get_current_user),
    service: AnalyticsService = Depends(get_analytics_service),
):
    try:
        return await service.get_time_in_range(
            dataset_id=dataset_id,
            user_id=user.id,
            start=start,
            end=end,
            lower_bound=lower_bound,
            upper_bound=upper_bound,
        )
    except DatasetNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
