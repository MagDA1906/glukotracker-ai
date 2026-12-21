from typing import Any

import pytest
from httpx import AsyncClient, Response


async def create_dataset(client: AsyncClient) -> str:
    response = await client.post(
        "/api/v1/datasets",
        json={"name": "Uniqueness test"},
    )
    assert response.status_code == 201
    return response.json()["id"]


def item(measured_at: str, value: str) -> dict[str, str]:
    return {"measured_at": measured_at, "value": value}


async def post_bulk(
    client: AsyncClient,
    dataset_id: str,
    *measurements: dict[str, str],
) -> Response:
    return await client.post(
        f"/api/v1/datasets/{dataset_id}/measurements/bulk",
        json={"measurements": measurements},
    )


async def post_single(
    client: AsyncClient,
    dataset_id: str,
    measurement: dict[str, str],
) -> Response:
    return await client.post(
        f"/api/v1/datasets/{dataset_id}/measurements",
        json=measurement,
    )


async def stored(client: AsyncClient, dataset_id: str) -> list[dict[str, Any]]:
    response = await client.get(f"/api/v1/datasets/{dataset_id}/measurements")
    assert response.status_code == 200
    return response.json()


@pytest.mark.anyio
async def test_repeated_bulk_ingestion_returns_stored_measurements(
    client: AsyncClient,
):
    dataset_id = await create_dataset(client)
    measurements = [
        item("2026-12-20T08:05:00Z", "5.7"),
        item("2026-12-20T08:00:00Z", "5.4"),
    ]

    first = await post_bulk(client, dataset_id, *measurements)
    second = await post_bulk(client, dataset_id, *measurements)

    assert first.status_code == 201
    assert second.status_code == 201
    assert second.json() == first.json()
    assert len(await stored(client, dataset_id)) == 2


@pytest.mark.anyio
async def test_bulk_ingestion_reports_every_conflict_and_stores_nothing(
    client: AsyncClient,
):
    dataset_id = await create_dataset(client)
    await post_bulk(
        client,
        dataset_id,
        item("2026-12-20T08:00:00Z", "5.4"),
        item("2026-12-20T08:05:00Z", "5.7"),
    )
    before = await stored(client, dataset_id)

    response = await post_bulk(
        client,
        dataset_id,
        item("2026-12-20T08:10:00Z", "6.1"),
        item("2026-12-20T08:05:00Z", "6.0"),
        item("2026-12-20T08:15:00Z", "6.2"),
        item("2026-12-20T08:00:00Z", "5.9"),
    )

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Measurement conflicts with an existing value",
        "conflicts": [
            {
                "index": 1,
                "measured_at": "2026-12-20T08:05:00Z",
                "value": "6.00",
                "existing_value": "5.70",
            },
            {
                "index": 3,
                "measured_at": "2026-12-20T08:00:00Z",
                "value": "5.90",
                "existing_value": "5.40",
            },
        ],
    }
    assert await stored(client, dataset_id) == before


@pytest.mark.anyio
async def test_single_create_rejects_another_value_for_a_taken_moment(
    client: AsyncClient,
):
    dataset_id = await create_dataset(client)
    await post_single(client, dataset_id, item("2026-12-20T08:00:00Z", "5.4"))
    before = await stored(client, dataset_id)

    response = await post_single(
        client, dataset_id, item("2026-12-20T08:00:00Z", "5.9")
    )

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Measurement conflicts with an existing value",
        "conflicts": [
            {
                "measured_at": "2026-12-20T08:00:00Z",
                "value": "5.90",
                "existing_value": "5.40",
            },
        ],
    }
    assert await stored(client, dataset_id) == before


@pytest.mark.anyio
async def test_overlapping_bulk_ingestion_stores_only_new_measurements(
    client: AsyncClient,
):
    dataset_id = await create_dataset(client)
    first = await post_bulk(
        client, dataset_id, item("2026-12-20T08:05:00Z", "5.7")
    )

    second = await post_bulk(
        client,
        dataset_id,
        item("2026-12-20T08:10:00Z", "6.1"),
        item("2026-12-20T08:05:00Z", "5.7"),
        item("2026-12-20T08:00:00Z", "5.4"),
    )

    assert second.status_code == 201
    measurements = second.json()["measurements"]
    assert [m["value"] for m in measurements] == ["6.10", "5.70", "5.40"]
    assert measurements[1] == first.json()["measurements"][0]
    assert [m["value"] for m in await stored(client, dataset_id)] == [
        "5.40",
        "5.70",
        "6.10",
    ]


@pytest.mark.anyio
async def test_equal_items_in_one_request_refer_to_one_stored_measurement(
    client: AsyncClient,
):
    dataset_id = await create_dataset(client)

    response = await post_bulk(
        client,
        dataset_id,
        item("2026-12-20T08:00:00Z", "5.4"),
        item("2026-12-20T08:05:00Z", "5.7"),
        item("2026-12-20T08:00:00Z", "5.40"),
    )

    assert response.status_code == 201
    first, other, repeated = response.json()["measurements"]
    assert repeated == first
    assert other["id"] != first["id"]
    assert await stored(client, dataset_id) == [first, other]


@pytest.mark.anyio
async def test_different_values_for_one_moment_in_one_request_are_a_conflict(
    client: AsyncClient,
):
    dataset_id = await create_dataset(client)

    response = await post_bulk(
        client,
        dataset_id,
        item("2026-12-20T08:05:00Z", "5.7"),
        item("2026-12-20T08:00:00Z", "5.9"),
        item("2026-12-20T08:00:00Z", "5.4"),
    )

    assert response.status_code == 409
    assert response.json()["conflicts"] == [
        {
            "index": 2,
            "measured_at": "2026-12-20T08:00:00Z",
            "value": "5.40",
            "existing_value": "5.90",
        },
    ]
    assert await stored(client, dataset_id) == []


@pytest.mark.anyio
async def test_items_for_a_stored_moment_are_compared_with_the_stored_value(
    client: AsyncClient,
):
    dataset_id = await create_dataset(client)
    moment = "2026-12-20T08:00:00Z"
    await post_single(client, dataset_id, item(moment, "5.4"))

    response = await post_bulk(
        client,
        dataset_id,
        item(moment, "5.9"),
        item(moment, "6.0"),
        item(moment, "5.4"),
    )

    assert response.status_code == 409
    assert [
        (conflict["index"], conflict["existing_value"])
        for conflict in response.json()["conflicts"]
    ] == [(0, "5.40"), (1, "5.40")]


@pytest.mark.anyio
async def test_unknown_dataset_is_reported_before_a_conflict(client: AsyncClient):
    response = await post_bulk(
        client,
        "00000000-0000-0000-0000-000000000000",
        item("2026-12-20T08:00:00Z", "5.4"),
        item("2026-12-20T08:00:00Z", "5.9"),
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Dataset not found"}


@pytest.mark.anyio
async def test_repeated_single_create_returns_stored_measurement(
    client: AsyncClient,
):
    dataset_id = await create_dataset(client)

    first = await post_single(
        client, dataset_id, item("2026-12-20T08:00:00Z", "5.4")
    )
    second = await post_single(
        client, dataset_id, item("2026-12-20T08:00:00Z", "5.40")
    )

    assert first.status_code == 201
    assert second.status_code == 201
    assert second.json() == first.json()
    assert await stored(client, dataset_id) == [first.json()]


@pytest.mark.anyio
async def test_same_instant_in_another_time_zone_is_the_same_moment(
    client: AsyncClient,
):
    dataset_id = await create_dataset(client)
    first = await post_single(
        client, dataset_id, item("2026-12-20T08:00:00Z", "5.4")
    )

    repeat = await post_single(
        client, dataset_id, item("2026-12-20T11:00:00+03:00", "5.4")
    )
    conflict = await post_single(
        client, dataset_id, item("2026-12-20T11:00:00+03:00", "5.9")
    )

    assert repeat.status_code == 201
    assert repeat.json() == first.json()
    assert conflict.status_code == 409


@pytest.mark.anyio
async def test_repeat_without_time_zone_returns_stored_measurements(
    client: AsyncClient,
):
    dataset_id = await create_dataset(client)
    measurements = [
        item("2026-12-20T08:00:00", "5.4"),
        item("2026-12-20T12:00:00Z", "5.7"),
    ]

    first = await post_bulk(client, dataset_id, *measurements)
    second = await post_bulk(client, dataset_id, *measurements)

    assert first.status_code == 201
    assert second.status_code == 201
    assert second.json() == first.json()

    # The same moment, now written with the time zone the API reports.
    zoned = item(first.json()["measurements"][0]["measured_at"], "5.4")
    mixed = await post_bulk(client, dataset_id, measurements[0], zoned)

    assert mixed.status_code == 201
    assert mixed.json()["measurements"] == [first.json()["measurements"][0]] * 2


@pytest.mark.anyio
async def test_same_moment_in_another_dataset_is_not_a_conflict(
    client: AsyncClient,
):
    moment = "2026-12-20T08:00:00Z"
    first_id = await create_dataset(client)
    second_id = await create_dataset(client)

    # The second round repeats both, when the moment is taken in each Dataset.
    for _ in range(2):
        first = await post_bulk(client, first_id, item(moment, "5.4"))
        second = await post_bulk(client, second_id, item(moment, "5.9"))

        assert first.status_code == 201
        assert second.status_code == 201
        assert first.json()["measurements"] == await stored(client, first_id)
        assert second.json()["measurements"] == await stored(client, second_id)


@pytest.mark.anyio
async def test_analytics_work_after_repeated_bulk_ingestion(client: AsyncClient):
    dataset_id = await create_dataset(client)
    for _ in range(2):
        await post_bulk(
            client,
            dataset_id,
            item("2026-12-20T08:00:00Z", "5.0"),
            item("2026-12-20T08:10:00Z", "12.0"),
        )
    period = {
        "start": "2026-12-20T08:00:00Z",
        "end": "2026-12-20T08:20:00Z",
    }
    analytics = f"/api/v1/datasets/{dataset_id}/analytics"

    statistics = await client.get(f"{analytics}/statistics", params=period)
    time_in_range = await client.get(
        f"{analytics}/time-in-range",
        params={**period, "lower_bound": "3.9", "upper_bound": "10.0"},
    )

    assert statistics.status_code == 200
    assert statistics.json()["count"] == 2
    assert time_in_range.status_code == 200, time_in_range.text
    assert float(time_in_range.json()["tir_percentage"]) == 50
