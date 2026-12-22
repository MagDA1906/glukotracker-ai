import asyncio

from argon2 import PasswordHasher

_hasher = PasswordHasher()


async def hash_password(password: str) -> str:
    """Return an Argon2id hash of the password.

    Hashing is slow on purpose, so it runs in a worker thread. Do not call this
    with a database transaction open.
    """
    return await asyncio.to_thread(_hasher.hash, password)
