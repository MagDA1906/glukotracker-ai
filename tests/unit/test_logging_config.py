from pathlib import Path

import pytest

from tests.processes import run_python

# Logs like the assistant does, in a process configured like the API.
LOG = """
import logging
import sys
if "configured" in sys.argv:
    logging.basicConfig(format="CUSTOM %(message)s")
import app.main

logging.getLogger("app.services.assistant.service").info("Question answered")
"""


@pytest.mark.parametrize(
    ("args", "prefix"),
    [([], "INFO app.services.assistant.service: "), (["configured"], "CUSTOM ")],
    ids=["default", "configured by the starter"],
)
def test_messages_of_the_application_are_shown_once(
    project: Path, args: list[str], prefix: str
):
    result = run_python(project, "-c", LOG, *args, JWT_SECRET="x" * 32)

    assert result.returncode == 0, result.stderr
    (line,) = result.stderr.splitlines()
    assert line.endswith(f"{prefix}Question answered")


def test_level_set_by_the_starter_is_kept(project: Path):
    log = 'import logging\nlogging.getLogger("app").setLevel("WARNING")\n' + LOG

    result = run_python(project, "-c", log, JWT_SECRET="x" * 32)

    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
