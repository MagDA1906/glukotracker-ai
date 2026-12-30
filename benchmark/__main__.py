"""python -m benchmark run, and then: python -m benchmark report FILE"""

import argparse
import asyncio
from datetime import datetime
from pathlib import Path

from benchmark.questions import load
from benchmark.report import build_report, score_file, write_verdicts

RESULTS = Path(__file__).with_name("results")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m benchmark")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="ask the real model")
    run.add_argument("--model", help="the default is OLLAMA_MODEL")
    run.add_argument("--repeats", type=int, default=3)
    run.add_argument("--only", nargs="+", metavar="ID", help="ids or their beginnings")
    run.add_argument(
        "--output",
        type=Path,
        default=RESULTS / f"{datetime.now():%Y-%m-%d-%H%M}.jsonl",
        help="a file that exists is continued",
    )

    report = commands.add_parser("report", help="score saved runs, without the model")
    report.add_argument("file", type=Path)

    arguments = parser.parse_args()
    if arguments.command == "run":
        _run(arguments)
    _report(arguments.output if arguments.command == "run" else arguments.file)


def _run(arguments: argparse.Namespace) -> None:
    # Only here, because it needs the database and the settings of the API.
    from app.api.config import OLLAMA_MODEL
    from benchmark.run import RunError, run

    questions = [
        question
        for question in load().questions
        if not arguments.only or question.id.startswith(tuple(arguments.only))
    ]
    try:
        asyncio.run(
            run(
                questions,
                model=arguments.model or OLLAMA_MODEL,
                repeats=arguments.repeats,
                output=arguments.output,
            )
        )
    except RunError as error:
        raise SystemExit(str(error)) from None


def _report(path: Path) -> None:
    runs = score_file(path, load())
    if not runs:
        raise SystemExit("There are no runs.")
    verdicts = path.with_suffix(".verdicts.json")
    count = write_verdicts(verdicts, runs)
    report = path.with_suffix(".md")
    report.write_text(build_report(runs, verdicts), "utf-8")
    print(f"{report}\n{verdicts}: {count} answers to read, then run the report again")


if __name__ == "__main__":
    main()
