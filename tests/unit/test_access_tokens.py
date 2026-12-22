import secrets
import time
from uuid import uuid4

import jwt
import pytest

from app.services.errors import InvalidAccessTokenError
from app.services.tokens import AccessTokens

SECRET = secrets.token_urlsafe(32)


def test_token_identifies_the_user_for_an_hour():
    user_id = uuid4()
    before = int(time.time())

    token = AccessTokens(SECRET).create(user_id)

    assert AccessTokens(SECRET).read_user_id(token) == user_id
    claims = jwt.decode(token, SECRET, algorithms=["HS256"])
    assert set(claims) == {"sub", "iat", "exp"}
    assert before <= claims["iat"] <= time.time()
    assert claims["exp"] - claims["iat"] == 3600


def test_token_signed_with_another_secret_is_rejected():
    token = AccessTokens(secrets.token_urlsafe(32)).create(uuid4())

    with pytest.raises(InvalidAccessTokenError):
        AccessTokens(SECRET).read_user_id(token)
