"""API settings. Only the API imports this: Alembic must run without them."""

import math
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


def _read_flag(name: str, default: str) -> bool:
    value = os.getenv(name, default).lower()
    if value not in ("true", "false"):
        raise RuntimeError(f"{name} must be true or false.")

    return value == "true"


def _read_seconds(name: str, default: str) -> float:
    try:
        seconds = float(os.getenv(name, default))
    except ValueError:
        seconds = math.nan

    if not 0 < seconds < math.inf:
        raise RuntimeError(f"{name} must be a positive number of seconds.")

    return seconds


# Whoever runs this server receives the questions and the aggregates.
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3.5:4b")
OLLAMA_THINKING = _read_flag("OLLAMA_THINKING", "true")
ASSISTANT_DEADLINE_SECONDS = _read_seconds("ASSISTANT_DEADLINE_SECONDS", "120")
