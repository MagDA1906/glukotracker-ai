from decimal import Decimal

import pytest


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