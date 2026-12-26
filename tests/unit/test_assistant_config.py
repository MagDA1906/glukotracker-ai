import json
from pathlib import Path
from typing import Any

import pytest

from tests.processes import run_python

SECRET = "x" * 32

# Builds the provider like a request does, without contacting it.
SHOW_SETTINGS = """
import json
import app.main
from app.api.dependencies import get_assistant_deadline, get_llm_provider

provider = get_llm_provider()
print(json.dumps([
    provider.base_url, provider.model, provider.thinking, get_assistant_deadline()
]))
"""


def settings_in_use(project: Path, **settings: str) -> list[Any]:
    result = run_python(project, "-c", SHOW_SETTINGS, JWT_SECRET=SECRET, **settings)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_defaults_use_the_local_model(project: Path):
    assert settings_in_use(project) == [
        "http://127.0.0.1:11434",
        "qwen3.5:4b",
        True,
        120,
    ]


def test_settings_replace_the_defaults(project: Path):
    # Nothing listens there: the API starts without Ollama.
    assert settings_in_use(
        project,
        OLLAMA_BASE_URL="http://127.0.0.1:1",
        OLLAMA_MODEL="another:1b",
        OLLAMA_THINKING="false",
        ASSISTANT_DEADLINE_SECONDS="30.5",
    ) == ["http://127.0.0.1:1", "another:1b", False, 30.5]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("OLLAMA_BASE_URL", ""),
        ("OLLAMA_BASE_URL", "127.0.0.1:11434"),
        ("OLLAMA_BASE_URL", "http://127.0.0.1:port"),
        ("OLLAMA_THINKING", "maybe"),
        ("ASSISTANT_DEADLINE_SECONDS", "soon"),
        ("ASSISTANT_DEADLINE_SECONDS", "0"),
        ("ASSISTANT_DEADLINE_SECONDS", "nan"),
        ("ASSISTANT_DEADLINE_SECONDS", "inf"),
    ],
)
def test_api_does_not_start_with_an_invalid_setting(
    project: Path, name: str, value: str
):
    result = run_python(
        project, "-c", "import app.main", JWT_SECRET=SECRET, **{name: value}
    )

    assert result.returncode != 0
    assert f"{name} must be" in result.stderr


def test_alembic_ignores_the_assistant_settings(project: Path):
    result = run_python(
        project,
        *["-m", "alembic", "upgrade", "head", "--sql"],
        ASSISTANT_DEADLINE_SECONDS="invalid",
    )

    assert result.returncode == 0, result.stderr
