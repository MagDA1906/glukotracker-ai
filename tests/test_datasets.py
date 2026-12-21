import pytest
from httpx import AsyncClient


@pytest.mark.anyio
async def test_create_and_get_dataset(client: AsyncClient):
    create_response = await client.post(
        "/api/v1/datasets",
        json={"name": "Test dataset"},
    )

    assert create_response.status_code == 201

    created_dataset = create_response.json()
    dataset_id = created_dataset["id"]

    get_response = await client.get(
        f"/api/v1/datasets/{dataset_id}",
    )

    assert get_response.status_code == 200

    retrieved_dataset = get_response.json()

    assert retrieved_dataset["id"] == dataset_id
    assert retrieved_dataset["name"] == "Test dataset"
    assert retrieved_dataset["created_at"] == created_dataset["created_at"]


@pytest.mark.anyio
async def test_get_nonexistent_dataset(client: AsyncClient):
    dataset_id = "00000000-0000-0000-0000-000000000000"

    response = await client.get(
        f"/api/v1/datasets/{dataset_id}",
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Dataset not found"}


@pytest.mark.anyio
async def test_create_dataset_with_empty_name(client: AsyncClient):
    response = await client.post(
        "/api/v1/datasets",
        json={"name": ""},
    )

    assert response.status_code == 422


@pytest.mark.anyio
async def test_get_dataset_with_invalid_uuid(client: AsyncClient):
    response = await client.get(
        "/api/v1/datasets/not-a-uuid",
    )

    assert response.status_code == 422
