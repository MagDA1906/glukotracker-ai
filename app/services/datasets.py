from uuid import UUID

from app.models.dataset import Dataset
from app.repositories.dataset import DatasetRepository
from app.services.errors import DatasetNotFoundError


async def get_existing_dataset(
    repository: DatasetRepository,
    dataset_id: UUID,
) -> Dataset:
    """Return the Dataset or raise DatasetNotFoundError.

    Every service that works with an existing Dataset uses this check. It does
    not open a transaction: writes call it inside their own.
    """
    dataset = await repository.get_by_id(dataset_id)

    if dataset is None:
        raise DatasetNotFoundError

    return dataset


class DatasetService:
    def __init__(self, repository: DatasetRepository):
        self.repository = repository

    async def get_dataset(self, dataset_id: UUID) -> Dataset:
        return await get_existing_dataset(self.repository, dataset_id)

    async def create_dataset(self, name: str) -> Dataset:
        async with self.repository.session.begin():
            dataset = await self.repository.create(name)

        await self.repository.session.refresh(dataset)

        return dataset
