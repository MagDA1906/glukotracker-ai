from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import engine
from app.models.dataset import Dataset
from app.models.glucose_measurement import GlucoseMeasurement
from app.repositories.analytics import AnalyticsRepository
from tests.users import insert_user


@pytest.mark.anyio
async def test_get_glucose_statistics(client):
    dataset_response = await client.post(
        "/api/v1/datasets",
        json={"name": "Analytics test"},
    )

    dataset_id = dataset_response.json()["id"]

    measurements = [
        {"measured_at": "2026-01-01T08:00:00Z", "value": "4.10"},
        {"measured_at": "2026-01-01T09:00:00Z", "value": "6.20"},
        {"measured_at": "2026-01-01T10:00:00Z", "value": "8.50"},
    ]

    for measurement in measurements:
        response = await client.post(
            f"/api/v1/datasets/{dataset_id}/measurements",
            json=measurement,
        )
        assert response.status_code == 201

    response = await client.get(
        f"/api/v1/datasets/{dataset_id}/analytics/statistics",
        params={
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-02T00:00:00Z",
        },
    )

    assert response.status_code == 200

    result = response.json()

    assert Decimal(result["mean"]) == Decimal(
        "6.266666666666666666666666667",
    )
    assert Decimal(result["minimum"]) == Decimal("4.10")
    assert Decimal(result["maximum"]) == Decimal("8.50")
    assert result["count"] == 3


@pytest.mark.anyio
async def test_get_glucose_statistics_with_empty_period(client):
    dataset_response = await client.post(
        "/api/v1/datasets",
        json={"name": "Empty analytics test"},
    )
    dataset_id = dataset_response.json()["id"]

    response = await client.get(
        f"/api/v1/datasets/{dataset_id}/analytics/statistics",
        params={
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-02T00:00:00Z",
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "mean": None,
        "minimum": None,
        "maximum": None,
        "count": 0,
    }


@pytest.mark.anyio
async def test_get_glucose_statistics_for_nonexistent_dataset(client):
    response = await client.get(
        "/api/v1/datasets/00000000-0000-0000-0000-000000000000/analytics/statistics",
        params={
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-02T00:00:00Z",
        },
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Dataset not found"}


@pytest.mark.anyio
async def test_get_glucose_statistics_with_invalid_period(client):
    dataset_response = await client.post(
        "/api/v1/datasets",
        json={"name": "Invalid period test"},
    )
    dataset_id = dataset_response.json()["id"]

    response = await client.get(
        f"/api/v1/datasets/{dataset_id}/analytics/statistics",
        params={
            "start": "2026-01-02T00:00:00Z",
            "end": "2026-01-01T00:00:00Z",
        },
    )

    assert response.status_code == 422


@pytest.mark.anyio
async def test_get_measurements_for_time_in_range():
    start = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)
    async with engine.connect() as connection:
        transaction = await connection.begin()

        try:
            async with AsyncSession(
                bind=connection,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            ) as session:
                dataset = Dataset(
                    name="TIR repository test",
                    user_id=await insert_user(connection),
                )
                session.add(dataset)
                await session.flush()

                session.add_all(
                    [
                        GlucoseMeasurement(
                            dataset_id=dataset.id,
                            measured_at=start - timedelta(minutes=5),
                            value=Decimal("5.0"),
                        ),
                        GlucoseMeasurement(
                            dataset_id=dataset.id,
                            measured_at=start + timedelta(minutes=5),
                            value=Decimal("6.0"),
                        ),
                        GlucoseMeasurement(
                            dataset_id=dataset.id,
                            measured_at=start + timedelta(minutes=10),
                            value=Decimal("7.0"),
                        ),
                    ]
                )
                await session.flush()

                repository = AnalyticsRepository(session)

                result = await repository.get_measurements_for_time_in_range(
                    dataset_id=dataset.id,
                    start=start,
                    end=start + timedelta(minutes=10),
                )

                assert len(result) == 2
                assert result[0].measured_at == start - timedelta(minutes=5)
                assert result[1].measured_at == start + timedelta(minutes=5)

        finally:
            await transaction.rollback()


@pytest.mark.anyio
async def test_get_time_in_range(client):
    dataset_response = await client.post(
        "/api/v1/datasets",
        json={"name": "TIR analytics test"},
    )
    dataset_id = dataset_response.json()["id"]

    measurements = [
        {"measured_at": "2026-01-01T10:00:00Z", "value": "5.0"},
        {"measured_at": "2026-01-01T10:05:00Z", "value": "6.0"},
        {"measured_at": "2026-01-01T10:10:00Z", "value": "7.0"},
    ]

    for measurement in measurements:
        response = await client.post(
            f"/api/v1/datasets/{dataset_id}/measurements",
            json=measurement,
        )
        assert response.status_code == 201

    response = await client.get(
        f"/api/v1/datasets/{dataset_id}/analytics/time-in-range",
        params={
            "start": "2026-01-01T10:00:00Z",
            "end": "2026-01-01T10:15:00Z",
            "lower_bound": "3.9",
            "upper_bound": "10.0",
        },
    )

    assert response.status_code == 200

    result = response.json()

    assert result.keys() == {
        "in_range_duration",
        "below_range_duration",
        "above_range_duration",
        "valid_duration",
        "tir_percentage",
    }
    assert result["in_range_duration"] == "PT15M"
    assert result["below_range_duration"] == "PT0S"
    assert result["above_range_duration"] == "PT0S"
    assert result["valid_duration"] == "PT15M"
    assert Decimal(result["tir_percentage"]) == Decimal("100")


@pytest.mark.anyio
async def test_get_time_in_range_with_empty_period(client):
    dataset_response = await client.post(
        "/api/v1/datasets",
        json={"name": "Empty TIR test"},
    )
    dataset_id = dataset_response.json()["id"]

    response = await client.get(
        f"/api/v1/datasets/{dataset_id}/analytics/time-in-range",
        params={
            "start": "2026-01-01T10:00:00Z",
            "end": "2026-01-01T10:15:00Z",
            "lower_bound": "3.9",
            "upper_bound": "10.0",
        },
    )

    assert response.status_code == 200

    result = response.json()

    assert result["tir_percentage"] is None
    assert result["valid_duration"] == "PT0S"
    assert result["in_range_duration"] == "PT0S"


@pytest.mark.anyio
async def test_get_time_in_range_for_nonexistent_dataset(client):
    response = await client.get(
        "/api/v1/datasets/00000000-0000-0000-0000-000000000000/analytics/time-in-range",
        params={
            "start": "2026-01-01T10:00:00Z",
            "end": "2026-01-01T10:15:00Z",
            "lower_bound": "3.9",
            "upper_bound": "10.0",
        },
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Dataset not found"


@pytest.mark.anyio
async def test_get_time_in_range_with_invalid_bounds(client):
    dataset_response = await client.post(
        "/api/v1/datasets",
        json={"name": "Invalid TIR bounds test"},
    )
    dataset_id = dataset_response.json()["id"]

    response = await client.get(
        f"/api/v1/datasets/{dataset_id}/analytics/time-in-range",
        params={
            "start": "2026-01-01T10:00:00Z",
            "end": "2026-01-01T10:15:00Z",
            "lower_bound": "10.0",
            "upper_bound": "3.9",
        },
    )

    assert response.status_code == 422
    assert response.json()["detail"] == ("Lower bound must be less than upper bound")


@pytest.mark.anyio
async def test_get_glucose_statistics_does_not_report_storage_failure_as_404(
    client,
    monkeypatch,
):
    dataset_response = await client.post(
        "/api/v1/datasets",
        json={"name": "Storage failure test"},
    )
    dataset_id = dataset_response.json()["id"]

    async def fail(self, dataset_id, start, end):
        raise ValueError("Simulated storage failure")

    monkeypatch.setattr(AnalyticsRepository, "get_values", fail)

    # An unhandled error (HTTP 500 in production) is re-raised by the test
    # transport; a response here would mean it was mapped to a client error.
    with pytest.raises(ValueError, match="Simulated storage failure"):
        await client.get(
            f"/api/v1/datasets/{dataset_id}/analytics/statistics",
            params={
                "start": "2026-01-01T00:00:00Z",
                "end": "2026-01-02T00:00:00Z",
            },
        )


@pytest.mark.anyio
async def test_get_time_in_range_with_invalid_period(client):
    dataset_response = await client.post(
        "/api/v1/datasets",
        json={"name": "Invalid TIR period test"},
    )
    dataset_id = dataset_response.json()["id"]

    response = await client.get(
        f"/api/v1/datasets/{dataset_id}/analytics/time-in-range",
        params={
            "start": "2026-01-01T10:15:00Z",
            "end": "2026-01-01T10:00:00Z",
            "lower_bound": "3.9",
            "upper_bound": "10.0",
        },
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "Start must be earlier than end"
