from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
)


def _to_plain_address(value: object) -> object:
    if not isinstance(value, str):
        return value

    # EmailStr would accept "Name <address>" and silently drop the name.
    if "<" in value:
        raise ValueError("Email must be an address without a display name")

    return value.strip()


def _require_valid_unicode(password: SecretStr) -> SecretStr:
    try:
        password.get_secret_value().encode()
    except UnicodeEncodeError:
        raise ValueError("Password must be valid Unicode text") from None

    return password


# One form for every spelling, so that a person has one User per address.
Email = Annotated[
    EmailStr, BeforeValidator(_to_plain_address), AfterValidator(str.lower)
]

# Hashing needs the UTF-8 form, which an unpaired surrogate does not have.
Password = Annotated[SecretStr, AfterValidator(_require_valid_unicode)]


# Also limits login, to bound the hashing work of one request.
MAX_PASSWORD_LENGTH = 128


class RegisterRequest(BaseModel):
    email: Email
    password: Password = Field(min_length=12, max_length=MAX_PASSWORD_LENGTH)


class LoginRequest(BaseModel):
    email: Email
    password: Password = Field(max_length=MAX_PASSWORD_LENGTH)


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    created_at: datetime


class AccessTokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
