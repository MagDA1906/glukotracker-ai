import jwt
import pytest
from httpx import AsyncClient

from app.api.config import JWT_SECRET

REGISTER = "/api/v1/auth/register"
LOGIN = "/api/v1/auth/login"
CREDENTIALS = {"email": "ada@example.com", "password": "  correct horse battery  "}


@pytest.mark.anyio
async def test_login_returns_an_access_token_of_the_user(
    anonymous_client: AsyncClient,
):
    user = (await anonymous_client.post(REGISTER, json=CREDENTIALS)).json()

    response = await anonymous_client.post(LOGIN, json=CREDENTIALS)

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"access_token", "token_type", "expires_in"}
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 3600
    claims = jwt.decode(body["access_token"], JWT_SECRET, algorithms=["HS256"])
    assert claims["sub"] == user["id"]


@pytest.mark.anyio
async def test_login_normalises_the_email(anonymous_client: AsyncClient):
    await anonymous_client.post(REGISTER, json=CREDENTIALS)

    response = await anonymous_client.post(
        LOGIN, json={**CREDENTIALS, "email": " ADA@Example.com "}
    )

    assert response.status_code == 200


@pytest.mark.anyio
async def test_unknown_email_and_wrong_password_look_the_same(
    anonymous_client: AsyncClient,
):
    await anonymous_client.post(REGISTER, json=CREDENTIALS)

    unknown_email = await anonymous_client.post(
        LOGIN, json={**CREDENTIALS, "email": "bob@example.com"}
    )
    # Differs from the real password only in the surrounding spaces.
    wrong_password = await anonymous_client.post(
        LOGIN, json={**CREDENTIALS, "password": "correct horse battery"}
    )

    assert unknown_email.status_code == wrong_password.status_code == 401
    assert unknown_email.json() == {"detail": "Invalid email or password"}
    assert wrong_password.json() == unknown_email.json()
    assert wrong_password.headers == unknown_email.headers


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("password", "expected_status"),
    [("", 401), ("short", 401), ("a" * 128, 401), ("a" * 129, 422)],
)
async def test_login_limits_only_the_maximum_password_length(
    anonymous_client: AsyncClient, password: str, expected_status: int
):
    response = await anonymous_client.post(
        LOGIN, json={"email": "ada@example.com", "password": password}
    )

    assert response.status_code == expected_status
    if len(password) > 128:
        assert password not in response.text
