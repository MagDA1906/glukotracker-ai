"""Asks the real model through the API and saves everything that happened.

The measurements are written to the test database in a transaction that is never
committed.
"""

import json
import logging
import os
import secrets
import subprocess
import time
from collections.abc import Collection, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any
from unittest.mock import patch

from tests.database_guard import TEST_DATABASE, ensure_test_database

# The engine and the API read these at import time, so this must run before.
os.environ["DB_NAME"] = TEST_DATABASE
os.environ["JWT_SECRET"] = secrets.token_urlsafe(64)

import httpx
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.api.config import (
    ASSISTANT_DEADLINE_SECONDS,
    OLLAMA_BASE_URL,
    OLLAMA_THINKING,
)
from app.api.dependencies import get_llm_provider
from app.database.connection import engine
from app.database.session import get_session
from app.llm.ollama import CONTEXT_SIZE, OllamaProvider
from app.llm.provider import (
    LLMProvider,
    LLMResult,
    Message,
    TextAnswer,
    ToolDefinition,
    ToolResultMessage,
    UserMessage,
)
from app.main import app
from app.models.glucose_measurement import GlucoseMeasurement
from benchmark.data import NOW, TIMEZONE, measurements
from benchmark.questions import Question
from tests.assistant import ask, create_dataset, fixed_datetime
from tests.users import api_client, insert_user

ensure_test_database(engine.url)

ROOT = Path(__file__).parents[1]


class RunError(Exception):
    """The benchmark cannot go on."""


class Recorder:
    """Passes everything on to the provider and keeps what both sides said."""

    def __init__(self, provider: LLMProvider) -> None:
        self.provider = provider
        self.calls: list[dict[str, Any]] = []
        self._given = 0

    async def complete(
        self, messages: Sequence[Message], tools: Sequence[ToolDefinition]
    ) -> LLMResult:
        call: dict[str, Any] = {
            # What the backend added since the last call.
            "given": [
                message.content
                for message in messages[self._given :]
                if isinstance(message, UserMessage | ToolResultMessage)
            ]
        }
        self._given = len(messages)
        self.calls.append(call)
        started = time.monotonic()
        try:
            reply = await self.provider.complete(messages, tools)
        except BaseException as error:
            # Also a call that the deadline cancelled.
            call["error"] = type(error).__name__
            raise
        finally:
            call["seconds"] = round(time.monotonic() - started, 2)

        if isinstance(reply, TextAnswer):
            call["text"] = reply.text
        else:
            call["requests"] = [asdict(request) for request in reply.requests]
            call["thinking"] = reply.thinking
        return reply


async def run(
    questions: Sequence[Question], *, model: str, repeats: int, output: Path
) -> None:
    """Run what the file does not have yet, one question at a time."""
    # Every call is saved, so only warnings are of interest here.
    logging.getLogger("app").setLevel(logging.WARNING)
    about = await describe(model)
    done = _read_done(output, about)
    wanted = [
        (question, repeat)
        for repeat in range(1, repeats + 1)
        for question in questions
        if (question.id, repeat) not in done
    ]
    if not wanted:
        return

    output.parent.mkdir(parents=True, exist_ok=True)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        try:
            await _ask_all(wanted, connection, model=model, about=about, output=output)
        finally:
            app.dependency_overrides.clear()
            await transaction.rollback()
    await engine.dispose()


async def _ask_all(
    wanted: Sequence[tuple[Question, int]],
    connection: AsyncConnection,
    *,
    model: str,
    about: dict[str, Any],
    output: Path,
) -> None:
    async def use_connection():
        async with AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        ) as session:
            yield session

    app.dependency_overrides[get_session] = use_connection
    recorder: Recorder
    app.dependency_overrides[get_llm_provider] = lambda: recorder

    clock = patch(
        "app.services.assistant.service.datetime", fixed_datetime(NOW.isoformat())
    )
    with clock:
        async with api_client(await insert_user(connection)) as client:
            names = {question.dataset for question, _ in wanted}
            datasets = {
                name: await _create_dataset(client, connection, name) for name in names
            }
            for number, (question, repeat) in enumerate(wanted, start=1):
                recorder = Recorder(
                    OllamaProvider(
                        base_url=OLLAMA_BASE_URL, model=model, thinking=OLLAMA_THINKING
                    )
                )
                started = time.monotonic()
                response = await ask(
                    client,
                    datasets[question.dataset],
                    question=question.text,
                    timezone=TIMEZONE.key,
                )
                seconds = round(time.monotonic() - started, 2)
                if response.status_code not in (200, 502, 504):
                    # Not a result of the model, such as 503 without Ollama.
                    raise RunError(f"{question.id}: status {response.status_code}")

                body = response.json()
                line = {
                    "question": question.model_dump(),
                    "repeat": repeat,
                    "status": response.status_code,
                    "answer": body.get("answer"),
                    "tool_calls": body.get("tool_calls", []),
                    "model_calls": recorder.calls,
                    "seconds": seconds,
                    **about,
                }
                with output.open("a", encoding="utf-8") as file:
                    file.write(json.dumps(line, ensure_ascii=False) + "\n")
                print(
                    f"{number}/{len(wanted)} {question.id} {response.status_code}"
                    f" {seconds:.0f} s",
                    flush=True,
                )


async def _create_dataset(
    client: httpx.AsyncClient, connection: AsyncConnection, name: str
) -> str:
    dataset_id = await create_dataset(client, name=name)
    # Directly, because the endpoint takes 2000 at most.
    rows = [
        {"dataset_id": dataset_id, "measured_at": at, "value": value}
        for at, value in measurements(name)
    ]
    if rows:
        await connection.execute(insert(GlucoseMeasurement), rows)
    return dataset_id


async def describe(model: str) -> dict[str, Any]:
    """Say what is measured: the code, the model and its parameters."""
    try:
        async with httpx.AsyncClient(
            base_url=OLLAMA_BASE_URL, trust_env=False, timeout=10
        ) as client:
            response = await client.get("/api/tags")
            response.raise_for_status()
            digests = {m["name"]: m["digest"] for m in response.json()["models"]}
    except httpx.HTTPError as error:
        raise RunError(f"Ollama is not available: {type(error).__name__}") from None
    if model not in digests:
        raise RunError(f"Ollama has no model {model}.")

    return {
        # The last commit that changed the application, not the benchmark.
        "code_version": _git("log", "-1", "--format=%H", "--", "app"),
        "code_changed": bool(_git("status", "--porcelain", "--", "app")),
        "model": model,
        "digest": digests[model],
        "parameters": {
            "thinking": OLLAMA_THINKING,
            "temperature": 0,
            "context_size": CONTEXT_SIZE,
            "deadline_seconds": ASSISTANT_DEADLINE_SECONDS,
        },
        "now": NOW.isoformat(),
        "timezone": TIMEZONE.key,
    }


def _git(*arguments: str) -> str:
    return subprocess.run(
        ["git", "-C", str(ROOT), *arguments], capture_output=True, text=True, check=True
    ).stdout.strip()


def _read_done(output: Path, about: dict[str, Any]) -> Collection[tuple[str, int]]:
    if not output.exists():
        return ()
    runs = [json.loads(line) for line in output.read_text("utf-8").splitlines()]
    if any(run[name] != value for run in runs for name, value in about.items()):
        raise RunError(f"{output} has runs of other code, model or parameters.")
    return {(run["question"]["id"], run["repeat"]) for run in runs}
