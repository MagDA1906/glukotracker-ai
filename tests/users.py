"""Users and authenticated clients for tests.

Users are inserted directly, without slow hashing. Their tokens are real and go
through the same checks as in production.
"""

from uuid import UUID, uuid4

from httpx import ASGITransport, AsyncClient
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from app.api.config import JWT_SECRET
from app.main import app
from app.models.user import User
from app.services.tokens import AccessTokens


async def insert_user(connection: AsyncConnection) -> UUID:
    user_id = uuid4()
    await connection.execute(
        insert(User).values(
            id=user_id,
            email=f"{user_id}@example.com",
            password_hash="not a real hash",
        )
    )
    return user_id


def authorization(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def api_client(user_id: UUID | None = None) -> AsyncClient:
    """A client with the User's token, or without a token."""
    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers=(
            authorization(AccessTokens(JWT_SECRET).create(user_id)) if user_id else None
        ),
    )
