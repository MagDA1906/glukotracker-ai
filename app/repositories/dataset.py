from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.dataset import Dataset


class DatasetRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, dataset_id: UUID) -> Dataset | None:
        statement = select(Dataset).where(Dataset.id == dataset_id)

        result = await self.session.execute(statement)

        return result.scalar_one_or_none()

    async def create(self, name: str) -> Dataset:
        dataset = Dataset(name=name)

        self.session.add(dataset)
        await self.session.flush()

        return dataset
