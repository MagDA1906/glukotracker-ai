from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from alembic.util import CommandError
from psycopg.errors import NotNullViolation, UniqueViolation
from sqlalchemy import Connection, insert, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.database.connection import engine
from app.models.dataset import Dataset
from app.models.glucose_measurement import GlucoseMeasurement
from tests.users import insert_user

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
BEFORE_UNIQUE_MOMENT = "65a91eb8511a"
UNIQUE_MOMENT = "3f8c1d5a7b92"
USERS_AND_OPTIONAL_OWNER = "8b2e6f4c1d90"
MANDATORY_OWNER = "c4a7d09e5b13"

DATABASE_STATE = text(
    """
    SELECT
        (SELECT array_agg(version_num) FROM alembic_version),
        (SELECT array_agg(indexdef ORDER BY indexname)
         FROM pg_indexes WHERE schemaname = 'public'),
        (SELECT array_agg(conname || ' ' || pg_get_constraintdef(oid)
                          ORDER BY conname)
         FROM pg_constraint WHERE connamespace = 'public'::regnamespace),
        (SELECT array_agg(table_name || '.' || column_name || ' ' || data_type
                          || ' nullable: ' || is_nullable
                          ORDER BY table_name, column_name)
         FROM information_schema.columns WHERE table_schema = 'public'),
        (SELECT count(*) FROM datasets),
        (SELECT count(*) FROM glucose_measurements)
    """
)


async def database_state() -> tuple[Any, ...]:
    async with engine.connect() as connection:
        return tuple((await connection.execute(DATABASE_STATE)).one())


async def run_alembic(
    connection: AsyncConnection,
    alembic_command: Callable[[Config, str], None],
    revision: str,
) -> None:
    def run(sync_connection: Connection) -> None:
        config = Config()
        config.set_main_option("script_location", str(MIGRATIONS))
        config.attributes["connection"] = sync_connection
        alembic_command(config, revision)

    await connection.run_sync(run)


@pytest.mark.anyio
async def test_unique_moment_migration_fails_on_duplicates_and_keeps_them():
    state_before = await database_state()
    dataset_id = uuid4()
    measured_at = datetime(2026, 12, 20, 8, 0, tzinfo=UTC)
    duplicates = [
        {
            "id": uuid4(),
            "dataset_id": dataset_id,
            "measured_at": measured_at,
            "value": value,
        }
        for value in (Decimal("5.40"), Decimal("5.90"))
    ]

    async with engine.connect() as connection:
        transaction = await connection.begin()
        transaction_id = await connection.scalar(text("SELECT pg_current_xact_id()"))

        await run_alembic(connection, command.downgrade, BEFORE_UNIQUE_MOMENT)
        await connection.execute(
            insert(Dataset).values(id=dataset_id, name="Migration test")
        )
        await connection.execute(insert(GlucoseMeasurement), duplicates)

        savepoint = await connection.begin_nested()
        with pytest.raises(IntegrityError) as error:
            await run_alembic(connection, command.upgrade, UNIQUE_MOMENT)
        assert isinstance(error.value.orig, UniqueViolation)
        await savepoint.rollback()

        table = GlucoseMeasurement.__table__
        rows = await connection.execute(
            select(table.c.id, table.c.dataset_id, table.c.measured_at, table.c.value)
            .where(table.c.dataset_id == dataset_id)
            .order_by(table.c.value)
        )
        assert [dict(row) for row in rows.mappings()] == duplicates

        # Alembic neither committed nor replaced the outer transaction.
        assert transaction.is_active
        assert transaction_id == await connection.scalar(
            text("SELECT pg_current_xact_id()")
        )
        await transaction.rollback()

    assert await database_state() == state_before


@pytest.mark.anyio
async def test_users_migration_keeps_datasets_and_measurements():
    state_before = await database_state()
    dataset = {"id": uuid4(), "name": "Migration test"}
    measurement = {
        "id": uuid4(),
        "dataset_id": dataset["id"],
        "measured_at": datetime(2026, 12, 20, 8, 0, tzinfo=UTC),
        "value": Decimal("5.40"),
    }
    datasets = Dataset.__table__
    measurements = GlucoseMeasurement.__table__

    async with engine.connect() as connection:
        transaction = await connection.begin()

        async def assert_rows_are_kept() -> None:
            stored_dataset = await connection.execute(
                select(datasets.c.id, datasets.c.name).where(
                    datasets.c.id == dataset["id"]
                )
            )
            assert dict(stored_dataset.mappings().one()) == dataset

            stored_measurement = await connection.execute(
                select(*(measurements.c[name] for name in measurement)).where(
                    measurements.c.dataset_id == dataset["id"]
                )
            )
            assert dict(stored_measurement.mappings().one()) == measurement

        await run_alembic(connection, command.downgrade, UNIQUE_MOMENT)
        await connection.execute(insert(Dataset).values(**dataset))
        await connection.execute(insert(GlucoseMeasurement).values(**measurement))

        await run_alembic(connection, command.upgrade, USERS_AND_OPTIONAL_OWNER)
        await assert_rows_are_kept()
        owner = await connection.execute(
            text("SELECT user_id FROM datasets WHERE id = :id"), {"id": dataset["id"]}
        )
        assert owner.scalar_one() is None

        await run_alembic(connection, command.downgrade, UNIQUE_MOMENT)
        await assert_rows_are_kept()
        assert await connection.scalar(text("SELECT to_regclass('users')")) is None

        await transaction.rollback()

    assert await database_state() == state_before


@pytest.mark.anyio
async def test_mandatory_owner_migration_waits_until_every_dataset_has_an_owner():
    state_before = await database_state()
    datasets = Dataset.__table__
    ownerless = [{"id": uuid4(), "name": "First"}, {"id": uuid4(), "name": "Second"}]
    measurement = {
        "id": uuid4(),
        "dataset_id": ownerless[0]["id"],
        "measured_at": datetime(2026, 12, 20, 8, 0, tzinfo=UTC),
        "value": Decimal("5.40"),
    }

    async with engine.connect() as connection:
        transaction = await connection.begin()

        async def stored_rows() -> tuple[list[Any], list[Any]]:
            return (
                list(await connection.execute(select(datasets).order_by("name"))),
                list(await connection.execute(select(GlucoseMeasurement.__table__))),
            )

        async def insert_without_owner() -> None:
            async with connection.begin_nested():
                await connection.execute(
                    insert(Dataset).values(id=uuid4(), name="Ownerless")
                )

        await run_alembic(connection, command.downgrade, USERS_AND_OPTIONAL_OWNER)
        user_id = await insert_user(connection)
        await connection.execute(
            insert(Dataset).values(id=uuid4(), name="Owned", user_id=user_id)
        )
        await connection.execute(insert(Dataset), ownerless)
        await connection.execute(insert(GlucoseMeasurement).values(**measurement))
        rows = await stored_rows()

        # No savepoint: the revision itself must leave everything as it was.
        with pytest.raises(CommandError, match="owner: 2. Assign owners first"):
            await run_alembic(connection, command.upgrade, MANDATORY_OWNER)
        assert await stored_rows() == rows

        await connection.execute(
            update(Dataset).where(Dataset.user_id.is_(None)).values(user_id=user_id)
        )
        rows = await stored_rows()
        await run_alembic(connection, command.upgrade, MANDATORY_OWNER)
        assert await stored_rows() == rows
        with pytest.raises(IntegrityError) as error:
            await insert_without_owner()
        assert isinstance(error.value.orig, NotNullViolation)

        await run_alembic(connection, command.downgrade, USERS_AND_OPTIONAL_OWNER)
        assert await stored_rows() == rows
        await insert_without_owner()

        await transaction.rollback()

    assert await database_state() == state_before


@pytest.mark.anyio
async def test_empty_database_upgrades_to_head_in_one_step():
    state_before = await database_state()

    async with engine.connect() as connection:
        transaction = await connection.begin()

        await run_alembic(connection, command.downgrade, "base")
        assert await connection.scalar(text("SELECT to_regclass('datasets')")) is None
        await run_alembic(connection, command.upgrade, "head")
        # Everything but the row counts, which the downgrade has cleared.
        state = tuple((await connection.execute(DATABASE_STATE)).one())
        assert state[:-2] == state_before[:-2]

        await transaction.rollback()

    assert await database_state() == state_before
