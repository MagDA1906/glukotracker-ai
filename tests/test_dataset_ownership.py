from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import insert, select, text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.llm.provider import TextAnswer
from app.models.dataset import Dataset
from tests.llm import ScriptedProvider, UseProvider
from tests.operations import api_operations
from tests.users import api_client, insert_user

DATASETS = "/api/v1/datasets"
STORED = {"measured_at": "2026-12-20T08:00:00Z", "value": "5.40"}
NEW = {"measured_at": "2026-12-20T08:05:00Z", "value": "5.60"}
CONFLICTING = {**STORED, "value": "9.90"}
PERIOD = {"start": "2026-12-20T08:00:00Z", "end": "2026-12-20T09:00:00Z"}

# A valid request for every operation on an existing Dataset.
REQUESTS: dict[tuple[str, str], dict[str, Any]] = {
    ("get", "/api/v1/datasets/{dataset_id}"): {},
    ("get", "/api/v1/datasets/{dataset_id}/measurements"): {},
    ("post", "/api/v1/datasets/{dataset_id}/measurements"): {"json": NEW},
    ("post", "/api/v1/datasets/{dataset_id}/measurements/bulk"): {
        "json": {"measurements": [NEW]}
    },
    ("get", "/api/v1/datasets/{dataset_id}/analytics/statistics"): {"params": PERIOD},
    ("get", "/api/v1/datasets/{dataset_id}/analytics/time-in-range"): {
        "params": PERIOD | {"lower_bound": "3.9", "upper_bound": "10.0"}
    },
    ("post", "/api/v1/datasets/{dataset_id}/ask"): {"json": {"question": "Hello?"}},
}


@pytest.fixture(autouse=True)
def provider(use_provider: UseProvider) -> ScriptedProvider:
    """Only the owner's question gets this single answer."""
    return use_provider(ScriptedProvider(TextAnswer("Hello")))


async def send(
    client: AsyncClient, operation: tuple[str, str], dataset_id: str
) -> Response:
    method, path = operation
    return await client.request(
        method, path.replace("{dataset_id}", dataset_id), **REQUESTS[operation]
    )


async def create_dataset_with_measurement(client: AsyncClient) -> str:
    created = await client.post(DATASETS, json={"name": "Mine"})
    assert created.status_code == 201
    dataset_id = created.json()["id"]
    stored = await client.post(f"{DATASETS}/{dataset_id}/measurements", json=STORED)
    assert stored.status_code == 201
    return dataset_id


def assert_dataset_not_found(response: Response) -> None:
    assert response.status_code == 404
    assert response.json() == {"detail": "Dataset not found"}


def test_every_operation_on_a_dataset_is_covered_here():
    operations = {
        (method, path) for method, path in api_operations() if "{dataset_id}" in path
    }

    assert operations == set(REQUESTS)


@pytest.mark.anyio
@pytest.mark.parametrize("operation", REQUESTS, ids=" ".join)
async def test_another_users_dataset_looks_like_an_unknown_one(
    client: AsyncClient, other_client: AsyncClient, operation: tuple[str, str]
):
    dataset_id = await create_dataset_with_measurement(client)
    measurements = f"{DATASETS}/{dataset_id}/measurements"
    before = (await client.get(measurements)).json()

    foreign = await send(other_client, operation, dataset_id)
    unknown = await send(other_client, operation, str(uuid4()))

    assert_dataset_not_found(foreign)
    assert_dataset_not_found(unknown)
    assert foreign.headers == unknown.headers
    assert (await client.get(measurements)).json() == before

    # The same request works for the owner, so only ownership rejected it.
    assert (await send(client, operation, dataset_id)).is_success


@pytest.mark.anyio
@pytest.mark.parametrize("operation", REQUESTS, ids=" ".join)
async def test_dataset_without_an_owner_is_not_found(
    connection: AsyncConnection, client: AsyncClient, operation: tuple[str, str]
):
    # Datasets without an owner exist only between the two revisions that
    # introduce ownership. The schema change is rolled back with the test.
    await connection.execute(
        text("ALTER TABLE datasets ALTER COLUMN user_id DROP NOT NULL")
    )
    dataset_id = uuid4()
    await connection.execute(insert(Dataset).values(id=dataset_id, name="Old"))

    assert_dataset_not_found(await send(client, operation, str(dataset_id)))


@pytest.mark.anyio
async def test_owner_is_the_authenticated_user_whatever_the_request_says(
    connection: AsyncConnection,
):
    user_a, user_b = await insert_user(connection), await insert_user(connection)

    async with api_client(user_a) as client_a, api_client(user_b) as client_b:
        created = await client_a.post(
            DATASETS, json={"name": "Mine", "user_id": str(user_b)}
        )

        assert created.status_code == 201
        assert set(created.json()) == {"id", "name", "created_at"}
        dataset = f"{DATASETS}/{created.json()['id']}"
        assert (await client_a.get(dataset)).status_code == 200
        assert_dataset_not_found(await client_b.get(dataset))

    owner = await connection.scalar(
        select(Dataset.user_id).where(Dataset.id == created.json()["id"])
    )
    assert owner == user_a


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("path", "valid", "invalid"),
    [
        ("measurements", CONFLICTING, {}),
        ("measurements/bulk", {"measurements": [CONFLICTING]}, {"measurements": []}),
    ],
)
async def test_ownership_is_checked_after_fields_and_before_conflicts(
    client: AsyncClient,
    other_client: AsyncClient,
    path: str,
    valid: dict[str, Any],
    invalid: dict[str, Any],
):
    url = f"{DATASETS}/{await create_dataset_with_measurement(client)}/{path}"

    assert (await other_client.post(url, json=invalid)).status_code == 422
    assert_dataset_not_found(await other_client.post(url, json=valid))
    assert (await client.post(url, json=valid)).status_code == 409


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("path", "invalid"),
    [
        ("statistics", {"start": PERIOD["end"], "end": PERIOD["start"]}),
        ("time-in-range", {"start": PERIOD["end"], "end": PERIOD["start"]}),
        ("time-in-range", {"lower_bound": "10.0", "upper_bound": "3.9"}),
    ],
)
async def test_analytics_parameters_are_checked_before_ownership(
    client: AsyncClient, other_client: AsyncClient, path: str, invalid: dict[str, str]
):
    dataset_id = await create_dataset_with_measurement(client)
    params = PERIOD | {"lower_bound": "3.9", "upper_bound": "10.0"} | invalid

    for reader in (client, other_client):
        response = await reader.get(
            f"{DATASETS}/{dataset_id}/analytics/{path}", params=params
        )
        assert response.status_code == 422
