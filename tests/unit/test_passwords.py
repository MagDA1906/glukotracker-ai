import asyncio

import pytest

from app.services.passwords import hash_password

PASSWORD = "correct horse battery"


@pytest.mark.anyio
async def test_equal_passwords_get_different_hashes():
    first, second = await hash_password(PASSWORD), await hash_password(PASSWORD)

    assert first != second
    assert PASSWORD not in first


@pytest.mark.anyio
async def test_event_loop_keeps_running_while_hashing():
    hashing = asyncio.create_task(hash_password(PASSWORD))
    turns = 0

    while not hashing.done():
        turns += 1
        await asyncio.sleep(0)

    # Hashing on the event loop would finish within the first turns.
    assert turns > 10
