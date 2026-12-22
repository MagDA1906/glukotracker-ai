import asyncio
from collections.abc import Coroutine
from typing import Any

import pytest
from argon2 import extract_parameters

from app.services.passwords import DUMMY_HASH, hash_password, verify_password

PASSWORD = "correct horse battery"


async def event_loop_turns_during(work: Coroutine[Any, Any, object]) -> int:
    task = asyncio.create_task(work)
    turns = 0

    while not task.done():
        turns += 1
        await asyncio.sleep(0)

    await task
    return turns


@pytest.mark.anyio
async def test_equal_passwords_get_different_hashes():
    first, second = await hash_password(PASSWORD), await hash_password(PASSWORD)

    assert first != second
    assert PASSWORD not in first


@pytest.mark.anyio
async def test_only_the_same_password_is_verified():
    password_hash = await hash_password(PASSWORD)

    assert await verify_password(PASSWORD, password_hash)
    assert not await verify_password(PASSWORD + " ", password_hash)


@pytest.mark.anyio
async def test_nothing_is_verified_without_a_stored_hash():
    assert not await verify_password(PASSWORD, None)


@pytest.mark.anyio
async def test_dummy_hash_costs_as_much_as_a_real_one():
    real_hash = await hash_password(PASSWORD)

    assert extract_parameters(DUMMY_HASH) == extract_parameters(real_hash)


@pytest.mark.anyio
async def test_event_loop_keeps_running_during_password_work():
    password_hash = await hash_password(PASSWORD)

    # Work on the event loop, or no work at all, would finish in the first turns.
    assert await event_loop_turns_during(hash_password(PASSWORD)) > 10
    assert await event_loop_turns_during(verify_password(PASSWORD, password_hash)) > 10
    assert await event_loop_turns_during(verify_password(PASSWORD, None)) > 10
