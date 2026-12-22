"""API settings. Only the API imports this: Alembic must run without them."""

import os
from pathlib import Path

from dotenv import load_dotenv

# Variables that are already set take precedence over the file.
load_dotenv(Path(__file__).resolve().parents[2] / ".env")

MIN_JWT_SECRET_BYTES = 32

JWT_SECRET = os.getenv("JWT_SECRET", "")
if len(JWT_SECRET.encode()) < MIN_JWT_SECRET_BYTES:
    raise RuntimeError(
        f"JWT_SECRET must be set to at least {MIN_JWT_SECRET_BYTES} bytes."
        " See .env.example for a command that generates one."
    )
