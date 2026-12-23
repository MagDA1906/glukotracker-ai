import shutil
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A copy of the application that cannot see the developer's own .env."""
    shutil.copytree(REPO_ROOT / "app", tmp_path / "app")
    shutil.copytree(REPO_ROOT / "migrations", tmp_path / "migrations")
    shutil.copy(REPO_ROOT / "alembic.ini", tmp_path)
    return tmp_path
