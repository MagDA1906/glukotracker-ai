from app.models.user import User
from app.repositories.user import UserRepository
from app.services.errors import (
    EmailAlreadyRegisteredError,
    InvalidAccessTokenError,
    InvalidCredentialsError,
)
from app.services.passwords import hash_password, verify_password
from app.services.tokens import AccessTokens


class AuthService:
    def __init__(self, repository: UserRepository, tokens: AccessTokens):
        self.repository = repository
        self.tokens = tokens

    async def register(self, email: str, password: str) -> User:
        # Hashing is slow, so it finishes before the transaction starts.
        password_hash = await hash_password(password)

        async with self.repository.session.begin():
            user = await self.repository.create(email, password_hash)

        if user is None:
            raise EmailAlreadyRegisteredError

        return user

    async def login(self, email: str, password: str) -> str:
        """Return an access token for the User with these credentials."""
        async with self.repository.session.begin():
            user = await self.repository.get_by_email(email)

        # Verification is slow, so it starts after the transaction has ended.
        # It also runs without a User, to take the same time.
        verified = await verify_password(password, user.password_hash if user else None)

        if user is None or not verified:
            raise InvalidCredentialsError

        return self.tokens.create(user.id)

    async def get_user_by_token(self, token: str) -> User:
        """Return the User a valid token belongs to.

        The transaction ends here even if there is no such User, because the
        services called next open their own on the same session.
        """
        user_id = self.tokens.read_user_id(token)

        async with self.repository.session.begin():
            user = await self.repository.get_by_id(user_id)

        if user is None:
            raise InvalidAccessTokenError

        return user
