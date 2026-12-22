import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from httpx import AsyncClient, Response
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.api.config import JWT_SECRET
from app.api.dependencies import get_current_user
from app.database.connection import engine
from app.main import app
from app.models.dataset import Dataset
from app.models.user import User
from app.repositories.user import UserRepository
from app.services.auth import AuthService
from app.services.tokens import AccessTokens
from tests.users import api_client, authorization, insert_user

DATASETS = "/api/v1/datasets"
DATASET = f"{DATASETS}/{uuid4()}"

PUBLIC_OPERATIONS = {
    ("post", "/api/v1/auth/register"),
    ("post", "/api/v1/auth/login"),
    ("get", "/health"),
    ("get", "/health/db"),
}


def operations() -> set[tuple[str, str]]:
    return {
        (method, path)
        for path, methods in app.openapi()["paths"].items()
        for method in methods
    }


def assert_not_authenticated(response: Response) -> None:
    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}
    assert response.headers["WWW-Authenticate"] == "Bearer"


def claims(user_id: UUID, **changes: Any) -> dict[str, Any]:
    """Valid claims with changes; a claim changed to None is left out."""
    now = datetime.now(UTC)
    valid = {"sub": str(user_id), "iat": now, "exp": now + timedelta(minutes=5)}
    return {
        name: value for name, value in (valid | changes).items() if value is not None
    }


def sign(payload: dict[str, Any], *, algorithm: str = "HS256") -> str:
    return jwt.encode(payload, JWT_SECRET, algorithm=algorithm)


@pytest.mark.anyio
async def test_every_operation_outside_the_public_list_requires_a_token(
    anonymous_client: AsyncClient,
):
    protected = operations() - PUBLIC_OPERATIONS
    assert protected

    for method, path in sorted(protected):
        response = await anonymous_client.request(
            method, path.replace("{dataset_id}", str(uuid4()))
        )
        assert_not_authenticated(response)


@pytest.mark.anyio
async def test_public_operations_and_documentation_need_no_token(
    anonymous_client: AsyncClient,
):
    assert operations() >= PUBLIC_OPERATIONS

    for path in ("/health", "/health/db", "/docs", "/redoc", "/openapi.json"):
        assert (await anonymous_client.get(path)).status_code == 200
    for path in ("/api/v1/auth/register", "/api/v1/auth/login"):
        assert (await anonymous_client.post(path, json={})).status_code == 422


@pytest.mark.anyio
async def test_authentication_is_checked_before_fields_but_after_json_syntax(
    anonymous_client: AsyncClient,
):
    assert_not_authenticated(await anonymous_client.post(DATASETS, json={"name": ""}))
    assert_not_authenticated(await anonymous_client.get(f"{DATASETS}/not-a-uuid"))

    malformed = await anonymous_client.post(
        DATASETS, content="{", headers={"Content-Type": "application/json"}
    )
    assert malformed.status_code == 422


@pytest.mark.anyio
async def test_token_with_valid_claims_is_accepted(
    connection: AsyncConnection, anonymous_client: AsyncClient
):
    # The control for the rejected tokens below, which are built the same way.
    token = sign(claims(await insert_user(connection)))

    response = await anonymous_client.post(
        DATASETS, json={"name": "Mine"}, headers=authorization(token)
    )

    assert response.status_code == 201


@pytest.mark.anyio
@pytest.mark.parametrize(
    "changes",
    [
        {"sub": None},
        {"iat": None},
        {"exp": None},
        {"exp": datetime.now(UTC) - timedelta(minutes=1)},
        {"iat": datetime.now(UTC) + timedelta(days=1)},
        {"iat": "yesterday"},
        {"sub": "not-a-uuid"},
        {"sub": 5},
        {"sub": str(uuid4())},
    ],
    ids=[
        "no sub",
        "no iat",
        "no exp",
        "expired",
        "issued in the future",
        "invalid iat",
        "sub is not a UUID",
        "sub is not a string",
        "unknown User",
    ],
)
async def test_token_with_wrong_claims_is_rejected(
    connection: AsyncConnection,
    anonymous_client: AsyncClient,
    changes: dict[str, Any],
):
    user_id = await insert_user(connection)
    changes = dict(changes)
    if "iat" in changes and isinstance(changes["iat"], datetime):
        changes["exp"] = changes["iat"] + timedelta(minutes=5)
    token = sign(claims(user_id, **changes))

    assert_not_authenticated(
        await anonymous_client.get(DATASET, headers=authorization(token))
    )


@pytest.mark.anyio
async def test_token_with_wrong_signature_or_format_is_rejected(
    connection: AsyncConnection, anonymous_client: AsyncClient
):
    valid = claims(await insert_user(connection))
    headers = {
        "another secret": authorization(
            jwt.encode(valid, secrets.token_urlsafe(64), algorithm="HS256")
        ),
        "another algorithm": authorization(sign(valid, algorithm="HS512")),
        "unsigned": authorization(jwt.encode(valid, None, algorithm="none")),
        "malformed": authorization("not-a-token"),
        "empty": {"Authorization": "Bearer "},
        "another scheme": {"Authorization": f"Basic {sign(valid)}"},
    }

    for problem, header in headers.items():
        response = await anonymous_client.get(DATASET, headers=header)
        assert response.status_code == 401, problem
        assert_not_authenticated(response)


@pytest.mark.anyio
async def test_deleted_user_is_rejected_and_stores_nothing(
    connection: AsyncConnection, other_client: AsyncClient
):
    user_id = await insert_user(connection)
    async with api_client(user_id) as deleted_client:
        assert (await deleted_client.get(DATASET)).status_code == 404
        await connection.execute(delete(User).where(User.id == user_id))
        count_datasets = select(func.count()).select_from(Dataset)
        datasets_before = await connection.scalar(count_datasets)

        assert_not_authenticated(await deleted_client.get(DATASET))
        assert_not_authenticated(
            await deleted_client.post(DATASETS, json={"name": "Too late"})
        )

        assert await connection.scalar(count_datasets) == datasets_before

    response = await other_client.post(DATASETS, json={"name": "Still works"})
    assert response.status_code == 201


@pytest.mark.anyio
async def test_failed_user_lookup_leaves_no_open_transaction():
    tokens = AccessTokens(JWT_SECRET)
    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer", credentials=tokens.create(uuid4())
    )

    async with AsyncSession(engine) as session:
        with pytest.raises(HTTPException) as error:
            await get_current_user(
                credentials, AuthService(UserRepository(session), tokens)
            )

        assert error.value.status_code == 401
        assert not session.in_transaction()
        async with session.begin():
            assert await session.scalar(text("SELECT 1")) == 1


@pytest.mark.anyio
async def test_full_flow_with_a_token_from_login(anonymous_client: AsyncClient):
    credentials = {"email": "ada@example.com", "password": "correct horse battery"}
    await anonymous_client.post("/api/v1/auth/register", json=credentials)
    login = await anonymous_client.post("/api/v1/auth/login", json=credentials)
    anonymous_client.headers.update(authorization(login.json()["access_token"]))

    created = await anonymous_client.post(DATASETS, json={"name": "Mine"})
    assert created.status_code == 201
    dataset = f"{DATASETS}/{created.json()['id']}"

    single = await anonymous_client.post(
        f"{dataset}/measurements",
        json={"measured_at": "2026-12-20T08:00:00Z", "value": "5.4"},
    )
    assert single.status_code == 201
    bulk = await anonymous_client.post(
        f"{dataset}/measurements/bulk",
        json={
            "measurements": [{"measured_at": "2026-12-20T08:05:00Z", "value": "5.6"}]
        },
    )
    assert bulk.status_code == 201

    period = {"start": "2026-12-20T08:00:00Z", "end": "2026-12-20T09:00:00Z"}
    statistics = await anonymous_client.get(
        f"{dataset}/analytics/statistics", params=period
    )
    assert statistics.status_code == 200
    assert statistics.json()["count"] == 2
    time_in_range = await anonymous_client.get(
        f"{dataset}/analytics/time-in-range",
        params=period | {"lower_bound": "3.9", "upper_bound": "10.0"},
    )
    assert time_in_range.status_code == 200
