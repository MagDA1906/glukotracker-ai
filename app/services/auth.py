from app.models.user import User
from app.repositories.user import UserRepository
from app.services.errors import EmailAlreadyRegisteredError
from app.services.passwords import hash_password


class AuthService:
    def __init__(self, repository: UserRepository):
        self.repository = repository

    async def register(self, email: str, password: str) -> User:
        # Hashing is slow, so it finishes before the transaction starts.
        password_hash = await hash_password(password)

        async with self.repository.session.begin():
            user = await self.repository.create(email, password_hash)

        if user is None:
            raise EmailAlreadyRegisteredError

        return user
