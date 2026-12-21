import pytest
from httpx import AsyncClient

from app.repositories.glucose_measurement import GlucoseMeasurementRepository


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

async def _create_dataset(client: AsyncClient) -> str:
    response = await client.post(
        "/api/v1/datasets",
        json={"name": "Bulk ingestion test"},
    )
    assert response.status_code == 201
    return response.json()["id"]


@pytest.mark.anyio
async def test_bulk_ingestion_stores_all_measurements_in_request_order(
    client: AsyncClient,
):
    dataset_id = await _create_dataset(client)

    response = await client.post(
        f"/api/v1/datasets/{dataset_id}/measurements/bulk",
        json={
            "measurements": [
                {"measured_at": "2026-12-20T08:05:00Z", "value": 5.7},
                {"measured_at": "2026-12-20T08:00:00Z", "value": 5.4},
            ],
        },
    )

    assert response.status_code == 201, response.text

    measurements = response.json()["measurements"]

    assert [m["measured_at"] for m in measurements] == [
        "2026-12-20T08:05:00Z",
        "2026-12-20T08:00:00Z",
    ]
    assert [m["value"] for m in measurements] == ["5.70", "5.40"]
    for measurement in measurements:
        assert measurement["dataset_id"] == dataset_id
        assert measurement["id"]
        assert measurement["created_at"]

    stored = await client.get(f"/api/v1/datasets/{dataset_id}/measurements")
    assert [m["value"] for m in stored.json()] == ["5.40", "5.70"]


@pytest.mark.anyio
async def test_bulk_ingestion_rejects_empty_list(client: AsyncClient):
    dataset_id = await _create_dataset(client)

    response = await client.post(
        f"/api/v1/datasets/{dataset_id}/measurements/bulk",
        json={"measurements": []},
    )

    assert response.status_code == 422


@pytest.mark.anyio
async def test_bulk_ingestion_rejects_more_than_2000_measurements(
    client: AsyncClient,
):
    dataset_id = await _create_dataset(client)

    response = await client.post(
        f"/api/v1/datasets/{dataset_id}/measurements/bulk",
        json={
            "measurements": [
                {"measured_at": "2026-12-20T08:00:00Z", "value": 5.4},
            ]
            * 2001,
        },
    )

    assert response.status_code == 422

    stored = await client.get(f"/api/v1/datasets/{dataset_id}/measurements")
    assert stored.json() == []


@pytest.mark.anyio
async def test_bulk_ingestion_rejects_whole_request_with_invalid_item(
    client: AsyncClient,
):
    dataset_id = await _create_dataset(client)

    response = await client.post(
        f"/api/v1/datasets/{dataset_id}/measurements/bulk",
        json={
            "measurements": [
                {"measured_at": "2026-12-20T08:00:00Z", "value": 5.4},
                {"measured_at": "2026-12-20T08:05:00Z", "value": 0},
                {"measured_at": "2026-12-20T08:10:00Z", "value": 5.9},
            ],
        },
    )

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == [
        "body",
        "measurements",
        1,
        "value",
    ]

    stored = await client.get(f"/api/v1/datasets/{dataset_id}/measurements")
    assert stored.json() == []


@pytest.mark.anyio
async def test_bulk_ingestion_for_nonexistent_dataset(client: AsyncClient):
    response = await client.post(
        "/api/v1/datasets/00000000-0000-0000-0000-000000000000"
        "/measurements/bulk",
        json={
            "measurements": [
                {"measured_at": "2026-12-20T08:00:00Z", "value": 5.4},
            ],
        },
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Dataset not found"}


@pytest.mark.anyio
async def test_bulk_ingestion_leaves_nothing_stored_when_saving_fails(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    # Request validation rejects bad payloads before they reach the database,
    # so a mid-save failure can only be simulated below the HTTP seam.
    dataset_id = await _create_dataset(client)

    create_many = GlucoseMeasurementRepository.create_many

    async def fail_after_partial_flush(self, dataset_id, measurements):
        await create_many(self, dataset_id, measurements[:1])
        raise RuntimeError("Simulated failure after partial flush")

    monkeypatch.setattr(
        GlucoseMeasurementRepository,
        "create_many",
        fail_after_partial_flush,
    )

    with pytest.raises(RuntimeError, match="Simulated failure"):
        await client.post(
            f"/api/v1/datasets/{dataset_id}/measurements/bulk",
            json={
                "measurements": [
                    {"measured_at": "2026-12-20T08:00:00Z", "value": 5.4},
                    {"measured_at": "2026-12-20T08:05:00Z", "value": 5.7},
                ],
            },
        )

    monkeypatch.undo()

    stored = await client.get(f"/api/v1/datasets/{dataset_id}/measurements")
    assert stored.status_code == 200
    assert stored.json() == []


@pytest.mark.anyio
async def test_bulk_ingestion_validates_body_before_checking_dataset(
    client: AsyncClient,
):
    response = await client.post(
        "/api/v1/datasets/00000000-0000-0000-0000-000000000000"
        "/measurements/bulk",
        json={"measurements": []},
    )

    assert response.status_code == 422


@pytest.mark.anyio
async def test_create_measurement_does_not_report_storage_failure_as_404(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    dataset_id = await _create_dataset(client)

    async def fail(self, dataset_id, measured_at, value):
        raise ValueError("Simulated storage failure")

    monkeypatch.setattr(GlucoseMeasurementRepository, "create", fail)

    # An unhandled error (HTTP 500 in production) is re-raised by the test
    # transport; a response here would mean it was mapped to a client error.
    with pytest.raises(ValueError, match="Simulated storage failure"):
        await client.post(
            f"/api/v1/datasets/{dataset_id}/measurements",
            json={"measured_at": "2026-12-20T08:00:00Z", "value": "5.40"},
        )


@pytest.mark.anyio
async def test_bulk_ingestion_does_not_report_storage_failure_as_404(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    dataset_id = await _create_dataset(client)

    async def fail(self, dataset_id, measurements):
        raise ValueError("Simulated storage failure")

    monkeypatch.setattr(GlucoseMeasurementRepository, "create_many", fail)

    with pytest.raises(ValueError, match="Simulated storage failure"):
        await client.post(
            f"/api/v1/datasets/{dataset_id}/measurements/bulk",
            json={
                "measurements": [
                    {"measured_at": "2026-12-20T08:00:00Z", "value": 5.4},
                ],
            },
        )


@pytest.mark.anyio
async def test_get_measurements_does_not_report_storage_failure_as_404(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    dataset_id = await _create_dataset(client)

    async def fail(self, dataset_id):
        raise ValueError("Simulated storage failure")

    monkeypatch.setattr(GlucoseMeasurementRepository, "get_by_dataset", fail)

    with pytest.raises(ValueError, match="Simulated storage failure"):
        await client.get(f"/api/v1/datasets/{dataset_id}/measurements")
