from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt

from app.services.errors import InvalidAccessTokenError

ACCESS_TOKEN_LIFETIME = timedelta(minutes=60)
ALGORITHM = "HS256"


class AccessTokens:
    def __init__(self, secret: str):
        self._secret = secret

    def create(self, user_id: UUID) -> str:
        issued_at = datetime.now(UTC)

        return jwt.encode(
            {
                "sub": str(user_id),
                "iat": issued_at,
                "exp": issued_at + ACCESS_TOKEN_LIFETIME,
            },
            self._secret,
            algorithm=ALGORITHM,
        )

    def read_user_id(self, token: str) -> UUID:
        """Return the id from a valid token or raise InvalidAccessTokenError.

        The User may no longer exist: the token alone cannot tell.
        """
        try:
            claims = jwt.decode(
                token,
                self._secret,
                algorithms=[ALGORITHM],
                # PyJWT checks these claims, but accepts a token without them.
                options={"require": ["sub", "iat", "exp"]},
            )
            return UUID(claims["sub"])
        except (jwt.InvalidTokenError, ValueError) as error:
            raise InvalidAccessTokenError from error
