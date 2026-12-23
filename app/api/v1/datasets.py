from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.api.dependencies import get_current_user, get_dataset_service
from app.models.user import User
from app.schemas.dataset import DatasetCreate, DatasetResponse
from app.services.datasets import DatasetService

router = APIRouter(
    prefix="/datasets",
    tags=["Datasets"],
    dependencies=[Depends(get_current_user)],
)


@router.post(
    "",
    response_model=DatasetResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_dataset(
    payload: DatasetCreate,
    user: User = Depends(get_current_user),
    service: DatasetService = Depends(get_dataset_service),
):
    return await service.create_dataset(user_id=user.id, name=payload.name)


@router.get(
    "/{dataset_id}",
    response_model=DatasetResponse,
)
async def get_dataset(
    dataset_id: UUID,
    user: User = Depends(get_current_user),
    service: DatasetService = Depends(get_dataset_service),
):
    return await service.get_dataset(dataset_id=dataset_id, user_id=user.id)
