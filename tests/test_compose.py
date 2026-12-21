import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.skipif(
    shutil.which("docker") is None,
    reason="Docker CLI is not installed, cannot validate compose.yaml",
)


def compose_config(tmp_path: Path, **db_env: str) -> subprocess.CompletedProcess[str]:
    """Resolve compose.yaml without starting containers or reading the real .env."""
    empty_env_file = tmp_path / "empty.env"
    empty_env_file.touch()
    env = {k: v for k, v in os.environ.items() if not k.startswith("DB_")}
    return subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            str(empty_env_file),
            "-f",
            str(REPO_ROOT / "compose.yaml"),
            "config",
            "--format",
            "json",
        ],
        env=env | db_env,
        capture_output=True,
        text=True,
    )


def test_database_gets_password_from_environment(tmp_path: Path):
    result = compose_config(tmp_path, DB_PASSWORD="from-env")

    assert result.returncode == 0, result.stderr
    db = json.loads(result.stdout)["services"]["db"]
    assert db["environment"]["POSTGRES_PASSWORD"] == "from-env"


@pytest.mark.parametrize(
    ("db_env", "published_port"),
    [({}, "5432"), ({"DB_PORT": "6543"}, "6543")],
    ids=["default-port", "custom-port"],
)
def test_database_listens_on_localhost_only(
    tmp_path: Path, db_env: dict[str, str], published_port: str
):
    result = compose_config(tmp_path, DB_PASSWORD="from-env", **db_env)

    assert result.returncode == 0, result.stderr
    db = json.loads(result.stdout)["services"]["db"]
    assert [(p["host_ip"], p["published"], p["target"]) for p in db["ports"]] == [
        ("127.0.0.1", published_port, 5432)
    ]


def test_missing_password_is_an_error(tmp_path: Path):
    result = compose_config(tmp_path)

    assert result.returncode != 0
    assert "DB_PASSWORD" in result.stderr
