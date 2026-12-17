from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.dependencies import get_analytics_service
from app.schemas.analytics import GlucoseStatisticsResponse
from app.services.analytics.service import AnalyticsService

router = APIRouter(
    prefix="/datasets/{dataset_id}/analytics",
    tags=["Analytics"],
)


@router.get(
    "/statistics",
    response_model=GlucoseStatisticsResponse,
)
async def get_statistics(
    dataset_id: UUID,
    start: datetime,
    end: datetime,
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
            start=start,
            end=end,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error