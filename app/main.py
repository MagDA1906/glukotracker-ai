from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import add_error_handlers
from app.api.logs import configure_logging
from app.api.v1.analytics import router as analytics_router
from app.api.v1.assistant import router as assistant_router
from app.api.v1.auth import router as auth_router
from app.api.v1.datasets import router as datasets_router
from app.api.v1.measurements import router as measurements_router
from app.database.connection import engine
from app.database.session import get_session

configure_logging()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield
    await engine.dispose()


app = FastAPI(
    title="GlukoTracker AI",
    description="AI-powered glucose analytics backend",
    version="0.1.0",
    lifespan=lifespan,
)

add_error_handlers(app)

app.include_router(auth_router, prefix="/api/v1")
app.include_router(datasets_router, prefix="/api/v1")
app.include_router(measurements_router, prefix="/api/v1")
app.include_router(analytics_router, prefix="/api/v1")
app.include_router(assistant_router, prefix="/api/v1")


@app.get("/health")
async def health_check():
    return {"status": "ok"}


@app.get("/health/db")
async def database_health_check(
    session: AsyncSession = Depends(get_session),
):
    await session.execute(text("SELECT 1"))
    return {"database": "ok"}
