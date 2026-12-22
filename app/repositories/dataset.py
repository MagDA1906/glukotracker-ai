from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.dataset import Dataset


class DatasetRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_owned(self, *, dataset_id: UUID, user_id: UUID) -> Dataset | None:
        statement = select(Dataset).where(
            Dataset.id == dataset_id,
            Dataset.user_id == user_id,
        )

        result = await self.session.execute(statement)

        return result.scalar_one_or_none()

    async def create(self, *, user_id: UUID, name: str) -> Dataset:
        dataset = Dataset(user_id=user_id, name=name)

        self.session.add(dataset)
        await self.session.flush()

        return dataset
