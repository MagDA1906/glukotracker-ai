from uuid import UUID

from app.models.dataset import Dataset
from app.repositories.dataset import DatasetRepository
from app.services.errors import DatasetNotFoundError


async def get_owned_dataset(
    repository: DatasetRepository,
    *,
    dataset_id: UUID,
    user_id: UUID,
) -> Dataset:
    """Return the User's Dataset or raise DatasetNotFoundError.

    The error is the same for an unknown Dataset and for another User's one, so
    it does not reveal that the Dataset exists.

    Every service that works with an existing Dataset uses this check. It does
    not open a transaction: writes call it inside their own.
    """
    dataset = await repository.get_owned(dataset_id=dataset_id, user_id=user_id)

    if dataset is None:
        raise DatasetNotFoundError

    return dataset


class DatasetService:
    def __init__(self, repository: DatasetRepository):
        self.repository = repository

    async def get_dataset(self, *, dataset_id: UUID, user_id: UUID) -> Dataset:
        return await get_owned_dataset(
            self.repository,
            dataset_id=dataset_id,
            user_id=user_id,
        )

    async def create_dataset(self, *, user_id: UUID, name: str) -> Dataset:
        async with self.repository.session.begin():
            dataset = await self.repository.create(user_id=user_id, name=name)

        await self.repository.session.refresh(dataset)

        return dataset
