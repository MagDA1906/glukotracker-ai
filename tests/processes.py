"""Fresh Python processes for tests of settings."""

import os
import subprocess
import sys
from pathlib import Path

API_SETTINGS = {
    "JWT_SECRET",
    "OLLAMA_BASE_URL",
    "OLLAMA_MODEL",
    "OLLAMA_THINKING",
    "ASSISTANT_DEADLINE_SECONDS",
}


def run_python(
    project: Path, *arguments: str, **settings: str
) -> subprocess.CompletedProcess[str]:
    """Run a fresh process, because the settings are read at import time."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("DB_") and key not in API_SETTINGS
    }
    return subprocess.run(
        [sys.executable, *arguments],
        cwd=project,
        env=env | {"DB_PASSWORD": "not-used"} | settings,
        capture_output=True,
        text=True,
    )
