import os
import subprocess
import sys
from pathlib import Path

import pytest


def run_python(
    project: Path, *arguments: str, **settings: str
) -> subprocess.CompletedProcess[str]:
    """Run a fresh process, because the settings are read at import time."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("DB_") and key != "JWT_SECRET"
    }
    return subprocess.run(
        [sys.executable, *arguments],
        cwd=project,
        env=env | {"DB_PASSWORD": "not-used"} | settings,
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize(
    "settings",
    [{}, {"JWT_SECRET": ""}, {"JWT_SECRET": "x" * 31}],
    ids=["unset", "empty", "short"],
)
def test_api_does_not_start_without_a_strong_secret(
    project: Path, settings: dict[str, str]
):
    result = run_python(project, "-c", "import app.main", **settings)

    assert result.returncode != 0
    assert "JWT_SECRET must be set to at least 32 bytes" in result.stderr
    assert "x" * 31 not in result.stderr


# 16 characters of two bytes each: the limit is in bytes.
@pytest.mark.parametrize("secret", ["x" * 32, "я" * 16])
def test_api_starts_with_a_secret_of_32_bytes(project: Path, secret: str):
    result = run_python(project, "-c", "import app.main", JWT_SECRET=secret)

    assert result.returncode == 0, result.stderr


def test_secret_is_loaded_from_dotenv_file(project: Path):
    (project / ".env").write_text(f"JWT_SECRET={'x' * 32}\n")

    result = run_python(project, "-c", "import app.main")

    assert result.returncode == 0, result.stderr


def test_alembic_runs_without_the_secret(project: Path):
    # Offline mode loads the whole migration environment without a database.
    result = run_python(project, "-m", "alembic", "upgrade", "head", "--sql")

    assert result.returncode == 0, result.stderr
    assert "CREATE TABLE users" in result.stdout
