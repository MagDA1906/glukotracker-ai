import asyncio

from sqlalchemy import text

from app.database.connection import engine


async def wait_until_blocked_by(pid: int, *, sessions: int = 1) -> None:
    """Wait until this many database sessions are blocked by the given one."""
    async with asyncio.timeout(10), engine.connect() as connection:
        while (
            await connection.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity"
                    " WHERE :pid = ANY (pg_blocking_pids(pid))"
                ),
                {"pid": pid},
            )
            or 0
        ) < sessions:
            await connection.rollback()
            await asyncio.sleep(0.01)
