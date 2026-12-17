import os

from sqlalchemy import URL
from sqlalchemy.ext.asyncio import create_async_engine

DATABASE_URL = URL.create(
    drivername="postgresql+psycopg",
    username=os.getenv("DB_USER", "app"),
    password=os.getenv("DB_PASSWORD", "local_dev_password"),
    host=os.getenv("DB_HOST", "localhost"),
    port=int(os.getenv("DB_PORT", "5432")),
    database=os.getenv("DB_NAME", "glukotracker"),
)

engine = create_async_engine(
    DATABASE_URL,
    pool_pre_ping=True,
)
