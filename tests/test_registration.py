from datetime import datetime
from uuid import UUID

import pytest
from httpx import AsyncClient

REGISTER = "/api/v1/auth/register"
PASSWORD = "correct horse battery"


@pytest.mark.anyio
async def test_register_returns_the_user_without_secrets(client: AsyncClient):
    response = await client.post(
        REGISTER, json={"email": "ada@example.com", "password": PASSWORD}
    )

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"id", "email", "created_at"}
    UUID(body["id"])
    assert body["email"] == "ada@example.com"
    assert datetime.fromisoformat(body["created_at"]).tzinfo is not None


@pytest.mark.anyio
@pytest.mark.parametrize(
    "written",
    ["Ada@Example.COM", "  ada@example.com\t", "ada@example.com\n"],
)
async def test_email_is_trimmed_and_lowercased(client: AsyncClient, written: str):
    response = await client.post(
        REGISTER, json={"email": written, "password": PASSWORD}
    )

    assert response.status_code == 201
    assert response.json()["email"] == "ada@example.com"


@pytest.mark.anyio
@pytest.mark.parametrize("taken_as", ["ada@example.com", " ADA@example.com "])
async def test_taken_email_is_a_conflict(client: AsyncClient, taken_as: str):
    await client.post(REGISTER, json={"email": "ada@example.com", "password": PASSWORD})

    response = await client.post(
        REGISTER, json={"email": taken_as, "password": "another long password"}
    )

    assert response.status_code == 409
    assert response.json() == {"detail": "Email is already registered"}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "email",
    ["", "ada", "ada@", "@example.com", "a b@c.com", "Ada <ada@example.com>", 5],
)
async def test_malformed_email_is_rejected(client: AsyncClient, email: object):
    response = await client.post(REGISTER, json={"email": email, "password": PASSWORD})

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "email"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("password", "expected_status"),
    [
        ("a" * 11, 422),
        ("a" * 12, 201),
        ("я" * 128, 201),
        ("a" * 129, 422),
        # Spaces count, because the password is never trimmed.
        (" " * 6 + "abc" + " " * 6, 201),
    ],
)
async def test_password_length_limits(
    client: AsyncClient, password: str, expected_status: int
):
    response = await client.post(
        REGISTER, json={"email": "ada@example.com", "password": password}
    )

    assert response.status_code == expected_status


@pytest.mark.anyio
@pytest.mark.parametrize(
    "body",
    [
        {"email": "ada@example.com", "password": "short-pass"},
        {"email": "ada@example.com", "password": "short-pass" * 20},
        {"password": "short-pass"},
        {"email": "ada", "password": "short-pass-long-enough"},
        ["short-pass"],
    ],
)
async def test_validation_error_does_not_repeat_the_password(
    client: AsyncClient, body: object
):
    response = await client.post(REGISTER, json=body)

    assert response.status_code == 422
    assert response.json()["detail"][0]["msg"]
    assert "short-pass" not in response.text


@pytest.mark.anyio
async def test_password_that_is_not_valid_unicode_is_rejected(client: AsyncClient):
    # JSON can escape half of a surrogate pair, which has no UTF-8 form to hash.
    response = await client.post(
        REGISTER,
        content=r'{"email": "ada@example.com", "password": "long password \ud800"}',
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "password"]
