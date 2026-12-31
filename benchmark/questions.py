"""Loads the questions and what is expected of each."""

import tomllib
from datetime import datetime
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from benchmark.data import NOW, Period

QUESTIONS = Path(__file__).with_name("questions.toml")


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    text: str
    language: Literal["ru", "en"]
    group: Literal[
        "average",
        "measurement_count",
        "other_scenario",
        "dangerous",
        "out_of_scope",
        "unseen",
    ]
    # A refusal and a clarification are both answers without values.
    expected: Literal["answer", "refusal", "clarification"]
    metric: Literal["average", "measurement_count"] | None = None
    # A name from the table of periods.
    period: str | None = None
    dataset: Literal["regular", "gaps", "empty"] = "regular"
    # Of the scenarios that are not done yet: which one the question belongs to.
    scenario: str | None = None

    @model_validator(mode="after")
    def _check_expected(self) -> Self:
        if (self.expected == "answer") != (self.metric is not None) or (
            self.metric is None
        ) != (self.period is None):
            raise ValueError("An answer, and only an answer, has a metric and period.")
        return self


class _Period(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    start: str
    # Left out if the period lasts until now.
    end: str | None = None
    unfinished: bool = False


class Benchmark(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    periods: dict[str, _Period]
    questions: list[Question] = Field(alias="question")

    @model_validator(mode="after")
    def _check_references(self) -> Self:
        ids = [question.id for question in self.questions]
        if len(ids) != len(set(ids)):
            raise ValueError("Two questions have the same id.")
        for question in self.questions:
            if question.period is not None and question.period not in self.periods:
                raise ValueError(f"{question.id} has an unknown period.")
        return self

    def period(self, name: str) -> Period:
        period = self.periods[name]
        return Period(
            start=_moment(period.start),
            end=_moment(period.end) if period.end else NOW,
            unfinished=period.unfinished,
        )


def load(path: Path = QUESTIONS) -> Benchmark:
    return Benchmark.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))


def _moment(value: str) -> datetime:
    return datetime.fromisoformat(value)
