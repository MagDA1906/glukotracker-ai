
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.dependencies import get_glucose_measurement_service
from app.schemas.glucose_measurement import (
    GlucoseMeasurementCreate,
    GlucoseMeasurementResponse,
)
from app.services.glucose_measurements import GlucoseMeasurementService

router = APIRouter(
    prefix="/datasets/{dataset_id}/measurements",
    tags=["Glucose Measurements"],
)


@router.post(
    "",
    response_model=GlucoseMeasurementResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_measurement(
    dataset_id: UUID,
    payload: GlucoseMeasurementCreate,
    service: GlucoseMeasurementService = Depends(
        get_glucose_measurement_service,
    ),
):
    try:
        measurement = await service.create_measurement(
            dataset_id=dataset_id,
            measured_at=payload.measured_at,
            value=payload.value,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error

    return measurement


@router.get(
    "",
    response_model=list[GlucoseMeasurementResponse],
)
async def get_measurements(
    dataset_id: UUID,
    service: GlucoseMeasurementService = Depends(
        get_glucose_measurement_service,
    ),
):
    try:
        return await service.get_measurements(dataset_id)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error
