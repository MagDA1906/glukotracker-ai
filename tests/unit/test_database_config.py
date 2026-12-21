import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import make_url

REPO_ROOT = Path(__file__).resolve().parents[2]

PRINT_DATABASE_URL = (
    "from app.database.connection import engine; "
    "print(engine.url.render_as_string(hide_password=False))"
)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A copy of the application that cannot see the developer's own .env."""
    shutil.copytree(REPO_ROOT / "app", tmp_path / "app")
    return tmp_path


def load_config(project: Path, **db_env: str) -> subprocess.CompletedProcess[str]:
    """Import the engine in a fresh process, because it is built at import time."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("DB_")}
    return subprocess.run(
        [sys.executable, "-c", PRINT_DATABASE_URL],
        cwd=project,
        env=env | db_env,
        capture_output=True,
        text=True,
    )


def test_connection_settings_come_from_environment(project: Path):
    result = load_config(
        project,
        DB_USER="alice",
        DB_PASSWORD="from-env",
        DB_HOST="db.example",
        DB_PORT="6543",
        DB_NAME="other",
    )

    assert result.returncode == 0, result.stderr
    url = make_url(result.stdout.strip())
    assert url.username == "alice"
    assert url.password == "from-env"
    assert url.host == "db.example"
    assert url.port == 6543
    assert url.database == "other"


@pytest.mark.parametrize("db_env", [{}, {"DB_PASSWORD": ""}], ids=["unset", "empty"])
def test_missing_password_is_an_error(project: Path, db_env: dict[str, str]):
    result = load_config(project, **db_env)

    assert result.returncode != 0
    assert "DB_PASSWORD is not set" in result.stderr


def test_password_is_loaded_from_dotenv_file(project: Path):
    (project / ".env").write_text("DB_PASSWORD=from-dotenv\n")

    result = load_config(project)

    assert result.returncode == 0, result.stderr
    assert make_url(result.stdout.strip()).password == "from-dotenv"


def test_environment_database_name_wins_over_dotenv_file(project: Path):
    (project / ".env").write_text("DB_PASSWORD=from-dotenv\nDB_NAME=glukotracker\n")

    result = load_config(project, DB_NAME="glukotracker_test")

    assert result.returncode == 0, result.stderr
    assert make_url(result.stdout.strip()).database == "glukotracker_test"
