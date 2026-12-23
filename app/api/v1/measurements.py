from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse

from app.api.dependencies import get_current_user, get_glucose_measurement_service
from app.models.user import User
from app.repositories.glucose_measurement import NewGlucoseMeasurement
from app.schemas.glucose_measurement import (
    BulkMeasurementConflictResponse,
    GlucoseMeasurementBulkCreate,
    GlucoseMeasurementBulkResponse,
    GlucoseMeasurementCreate,
    GlucoseMeasurementResponse,
    MeasurementConflictResponse,
)
from app.services.errors import DatasetNotFoundError, MeasurementConflictError
from app.services.glucose_measurements import GlucoseMeasurementService

router = APIRouter(
    prefix="/datasets/{dataset_id}/measurements",
    tags=["Glucose Measurements"],
    dependencies=[Depends(get_current_user)],
)


def _to_new_measurement(
    payload: GlucoseMeasurementCreate,
) -> NewGlucoseMeasurement:
    return NewGlucoseMeasurement(
        measured_at=payload.measured_at,
        value=payload.value,
    )


def _conflict_response(
    error: MeasurementConflictError,
    model: type[MeasurementConflictResponse | BulkMeasurementConflictResponse],
) -> JSONResponse:
    body = model.model_validate(
        {"detail": str(error), "conflicts": error.conflicts},
    )

    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=body.model_dump(mode="json"),
    )


@router.post(
    "",
    response_model=GlucoseMeasurementResponse,
    status_code=status.HTTP_201_CREATED,
    responses={status.HTTP_409_CONFLICT: {"model": MeasurementConflictResponse}},
)
async def create_measurement(
    dataset_id: UUID,
    payload: GlucoseMeasurementCreate,
    user: User = Depends(get_current_user),
    service: GlucoseMeasurementService = Depends(
        get_glucose_measurement_service,
    ),
):
    try:
        measurement = await service.create_measurement(
            dataset_id=dataset_id,
            user_id=user.id,
            measurement=_to_new_measurement(payload),
        )
    except DatasetNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error
    except MeasurementConflictError as error:
        return _conflict_response(error, MeasurementConflictResponse)

    return measurement


@router.post(
    "/bulk",
    response_model=GlucoseMeasurementBulkResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_409_CONFLICT: {"model": BulkMeasurementConflictResponse},
    },
)
async def create_measurements_bulk(
    dataset_id: UUID,
    payload: GlucoseMeasurementBulkCreate,
    user: User = Depends(get_current_user),
    service: GlucoseMeasurementService = Depends(
        get_glucose_measurement_service,
    ),
):
    try:
        measurements = await service.create_measurements(
            dataset_id=dataset_id,
            user_id=user.id,
            measurements=[_to_new_measurement(item) for item in payload.measurements],
        )
    except DatasetNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error
    except MeasurementConflictError as error:
        return _conflict_response(error, BulkMeasurementConflictResponse)

    return {"measurements": measurements}


@router.get(
    "",
    response_model=list[GlucoseMeasurementResponse],
)
async def get_measurements(
    dataset_id: UUID,
    user: User = Depends(get_current_user),
    service: GlucoseMeasurementService = Depends(
        get_glucose_measurement_service,
    ),
):
    try:
        return await service.get_measurements(
            dataset_id=dataset_id,
            user_id=user.id,
        )
    except DatasetNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error
