"""Argon2id password hashing.

Hashing and verification are slow on purpose, so they run in a worker thread.
Do not call them with a database transaction open.
"""

import asyncio
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

_hasher = PasswordHasher()

# Made by the same hasher as real hashes, so verifying it costs the same.
DUMMY_HASH = _hasher.hash(secrets.token_urlsafe())


async def hash_password(password: str) -> str:
    return await asyncio.to_thread(_hasher.hash, password)


async def verify_password(password: str, password_hash: str | None) -> bool:
    """Check the password against the hash of a User, or None without a User.

    Without a hash it does the same amount of work and returns False, so that
    the response time does not reveal whether the User exists.
    """
    matches = await asyncio.to_thread(_matches, password, password_hash or DUMMY_HASH)

    return matches and password_hash is not None


def _matches(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except VerifyMismatchError:
        return False
