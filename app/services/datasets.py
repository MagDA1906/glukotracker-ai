from uuid import UUID

from app.models.dataset import Dataset
from app.repositories.dataset import DatasetRepository


class DatasetService:
    def __init__(self, repository: DatasetRepository):
        self.repository = repository

    async def get_dataset(self, dataset_id: UUID) -> Dataset | None:
        return await self.repository.get_by_id(dataset_id)

    async def create_dataset(self, name: str) -> Dataset:
        async with self.repository.session.begin():
            dataset = await self.repository.create(name)

        await self.repository.session.refresh(dataset)

        return dataset
