import pytest
from httpx import AsyncClient


@pytest.mark.anyio
async def test_create_measurement(client: AsyncClient):
    dataset_response = await client.post(
        "/api/v1/datasets",
        json={"name": "Glucose test"},
    )
    assert dataset_response.status_code == 201

    dataset_id = dataset_response.json()["id"]

    measurement_response = await client.post(
        f"/api/v1/datasets/{dataset_id}/measurements",
        json={
            "measured_at": "2026-12-17T10:00:00Z",
            "value": "5.60",
        },
    )

    assert measurement_response.status_code == 201, measurement_response.text

    measurement = measurement_response.json()

    assert measurement["dataset_id"] == dataset_id
    assert measurement["measured_at"] == "2026-12-17T10:00:00Z"
    assert measurement["value"] == "5.60"
    assert "id" in measurement
    assert "created_at" in measurement

@pytest.mark.anyio
async def test_get_measurements(client: AsyncClient):
    dataset_response = await client.post(
        "/api/v1/datasets",
        json={"name": "Glucose test"},
    )
    dataset_id = dataset_response.json()["id"]

    for measured_at, value in [
        ("2026-12-17T10:00:00Z", "5.60"),
        ("2026-12-17T11:00:00Z", "6.20"),
    ]:
        response = await client.post(
            f"/api/v1/datasets/{dataset_id}/measurements",
            json={
                "measured_at": measured_at,
                "value": value,
            },
        )
        assert response.status_code == 201

    response = await client.get(
        f"/api/v1/datasets/{dataset_id}/measurements",
    )

    assert response.status_code == 200

    measurements = response.json()

    assert len(measurements) == 2
    assert measurements[0]["value"] == "5.60"
    assert measurements[1]["value"] == "6.20"

@pytest.mark.anyio
async def test_get_measurements_for_nonexistent_dataset(
    client: AsyncClient,
):
    response = await client.get(
        "/api/v1/datasets/00000000-0000-0000-0000-000000000000/measurements",
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Dataset not found"}

@pytest.mark.anyio
async def test_create_measurement_for_nonexistent_dataset(
    client: AsyncClient,
):
    response = await client.post(
        "/api/v1/datasets/00000000-0000-0000-0000-000000000000/measurements",
        json={
            "measured_at": "2026-12-17T10:00:00Z",
            "value": "5.60",
        },
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Dataset not found"}