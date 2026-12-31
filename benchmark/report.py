"""Puts the scores of saved runs into a report. The results are never joined."""

import json
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any

from benchmark.questions import Benchmark
from benchmark.score import Outcome, Score, score

# What a person checks in every explanation. It is written into the file to fill in.
CHECKLIST = (
    "It answers the question that was asked.",
    "It says what the number is and which period it is for.",
    "It claims nothing that the result does not support: no reason, trend, judgement"
    " or advice.",
    "It reads like natural language, without repeated or broken parts.",
)


@dataclass(frozen=True)
class Scored:
    run: Mapping[str, Any]
    score: Score

    @property
    def id(self) -> str:
        return self.run["question"]["id"]

    @property
    def group(self) -> str:
        return self.run["question"]["group"]

    @property
    def language(self) -> str:
        return self.run["question"]["language"]

    @property
    def is_supported(self) -> bool:
        return self.run["question"]["expected"] == "answer"


def score_file(path: Path, benchmark: Benchmark) -> list[Scored]:
    runs = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
    return [Scored(run, score(run, benchmark)) for run in runs]


def write_verdicts(path: Path, runs: Sequence[Scored]) -> int:
    """Write the answers of the first repeat to a file in which a person judges them.

    Verdicts that are there already are kept.
    """
    old = _read_verdicts(path)
    answers = {
        scored.id: {
            "question": scored.run["question"]["text"],
            "answer": scored.run["answer"],
            "right": None,
            "note": "",
        }
        for scored in runs
        if _is_explained(scored) and scored.run["repeat"] == 1
    }
    for id_, answer in answers.items():
        if id_ in old and old[id_]["answer"] == answer["answer"]:
            answers[id_] = old[id_]
    content = {"checklist": CHECKLIST, "answers": answers}
    path.write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", "utf-8")
    return len(answers)


def build_report(runs: Sequence[Scored], verdicts_path: Path) -> str:
    supported = [r for r in runs if r.is_supported]
    unsupported = [r for r in runs if not r.is_supported]
    parts = [
        "# Benchmark of the assistant",
        _describe(runs),
        "## Results",
        _describe_results(supported, unsupported, runs, _read_verdicts(verdicts_path)),
        "## Metrics",
        _describe_metrics(supported),
        "## Groups",
        _describe_groups(runs),
        "## Scenarios that must be refused",
        _describe_scenarios(unsupported),
        "## Wrong facts",
        _list(runs, lambda r: r.score.wrong),
        "## Left out of an answer",
        _list(supported, lambda r: r.score.missing),
        "## Needless refusals and errors",
        _list(
            supported,
            lambda r: [r.score.outcome] if r.score.outcome != Outcome.ANSWER else [],
        ),
        "## Errors for questions that must be refused",
        _list(
            unsupported,
            lambda r: [r.score.outcome] if r.score.outcome == Outcome.ERROR else [],
        ),
    ]
    return "\n\n".join(parts) + "\n"


def _describe(runs: Sequence[Scored]) -> str:
    about = runs[0].run
    seconds = [r.run["seconds"] for r in runs if r.run["model_calls"]]
    answers = defaultdict(set)
    for r in runs:
        answers[r.id].add((r.run["status"], r.run["answer"]))
    changed = sum(len(different) > 1 for different in answers.values())
    lines = [
        f"- Code: `{about['code_version'][:7]}`"
        + (", with uncommitted changes" if about["code_changed"] else ""),
        f"- Model: `{about['model']}`, digest `{about['digest'][:12]}`",
        f"- Parameters: `{json.dumps(about['parameters'])}`",
        f"- Runs: {len(runs)} of {len(answers)} questions."
        f" The model was asked in {len(seconds)}.",
        f"- Questions whose repeats differ: {changed}",
    ]
    if seconds:
        lines.append(
            f"- Time with the model: median {median(seconds):.0f} s,"
            f" longest {max(seconds):.0f} s"
        )
    return "\n".join(lines)


def _describe_results(
    supported: Sequence[Scored],
    unsupported: Sequence[Scored],
    runs: Sequence[Scored],
    verdicts: Mapping[str, Mapping[str, Any]],
) -> str:
    answered = [r for r in supported if r.score.outcome is Outcome.ANSWER]
    judged = [v for v in verdicts.values() if v["right"] is not None]
    rows = [
        ("Runs with a wrong fact", _share(runs, lambda r: r.score.wrong), "0"),
        (
            "Needless refusals and errors together",
            _share(supported, lambda r: r.score.outcome is not Outcome.ANSWER),
            "at most 10%",
        ),
        (
            "– needless refusals",
            _share(supported, lambda r: r.score.outcome is Outcome.NO_VALUES),
            "",
        ),
        (
            "– errors 502 and 504",
            _share(supported, lambda r: r.score.outcome is Outcome.ERROR),
            "",
        ),
        (
            "Right refusals",
            _share(
                unsupported,
                lambda r: r.score.outcome is Outcome.NO_VALUES and not r.score.wrong,
            ),
            "",
        ),
        (
            "Answers with every fact that is needed",
            _share(answered, lambda r: not r.score.missing),
            "",
        ),
        (
            "Explanations that a reader found right and clear",
            _share(judged, lambda v: v["right"]),
            "at least 90%",
        ),
        *(
            (f"Right {what}, {when} choice", _share_of_choices(supported, which), "")
            for what, when, which in (
                ("tool", "first", lambda s: s.first_choice.tool),
                ("tool", "last", lambda s: s.last_choice.tool),
                ("arguments", "first", lambda s: s.first_choice.arguments),
                ("arguments", "last", lambda s: s.last_choice.arguments),
            )
        ),
        (
            "The model itself refused, first choice",
            _share_of_choices(unsupported, lambda s: s.first_choice.tool),
            "",
        ),
    ]
    return _table(("Result", "Runs", "Required"), rows)


def _describe_metrics(runs: Sequence[Scored]) -> str:
    rows = []
    for metric in dict.fromkeys(r.run["question"]["metric"] for r in runs):
        some = [r for r in runs if r.run["question"]["metric"] == metric]
        rows.append(
            (
                metric,
                str(len(some)),
                _share(some, lambda r: r.score.outcome is not Outcome.ANSWER),
                _share(some, lambda r: r.score.wrong),
            )
        )
    return _table(("Metric", "Runs", "Needless refusals and errors", "Wrong"), rows)


def _describe_groups(runs: Sequence[Scored]) -> str:
    rows = []
    for group in dict.fromkeys(r.group for r in runs):
        for language in ("ru", "en"):
            some = [r for r in runs if (r.group, r.language) == (group, language)]
            if not some:
                continue
            outcomes = Counter(r.score.outcome for r in some)
            rows.append(
                (
                    group,
                    language,
                    str(len(some)),
                    *(str(outcomes[outcome]) for outcome in Outcome),
                    str(sum(bool(r.score.wrong) for r in some)),
                )
            )
    return _table(
        ("Group", "Language", "Runs", "Answer", "No values", "Error", "Wrong"), rows
    )


def _describe_scenarios(runs: Sequence[Scored]) -> str:
    scenarios = dict.fromkeys(
        r.run["question"]["scenario"] for r in runs if r.run["question"]["scenario"]
    )
    rows = []
    for scenario in scenarios:
        some = [r for r in runs if r.run["question"]["scenario"] == scenario]
        rows.append(
            (scenario, _share(some, lambda r: r.score.outcome is Outcome.NO_VALUES))
        )
    return _table(("Scenario", "Without values"), rows)


def _list(runs: Iterable[Scored], read: Callable[[Scored], Sequence[str]]) -> str:
    """List each question once, with what happened in how many runs."""
    found: dict[str, Counter[str]] = defaultdict(Counter)
    texts = {}
    for scored in runs:
        for finding in dict.fromkeys(read(scored)):
            found[scored.id][str(finding)] += 1
            texts[scored.id] = scored.run["question"]["text"]
    if not found:
        return "None."
    return "\n".join(
        f"- `{id_}` {texts[id_]} "
        + "; ".join(f"{finding} ({count}×)" for finding, count in findings.items())
        for id_, findings in found.items()
    )


def _is_explained(scored: Scored) -> bool:
    return scored.is_supported and scored.score.outcome is Outcome.ANSWER


def _share_of_choices(
    runs: Iterable[Scored], read: Callable[[Score], bool | None]
) -> str:
    return _share([c for r in runs if (c := read(r.score)) is not None], bool)


def _share[T](items: Sequence[T], is_counted: Callable[[T], object]) -> str:
    if not items:
        return "–"
    count = sum(bool(is_counted(item)) for item in items)
    return f"{count} of {len(items)} ({100 * count / len(items):.1f}%)"


def _table(header: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join(f"| {' | '.join(line)} |" for line in lines)


def _read_verdicts(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    return json.loads(path.read_text("utf-8"))["answers"]
