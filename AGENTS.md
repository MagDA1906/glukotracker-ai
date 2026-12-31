# GlukoTracker AI

AI-powered glucose analytics backend.

## Project Context

- Python 3.12+
- FastAPI
- PostgreSQL 17
- SQLAlchemy 2.x (async)
- Alembic
- pytest and Ruff
- Glucose measurements use mmol/L.

## Project Structure

The application follows a layered structure:

- `app/api/` — HTTP API and dependencies.
- `app/models/` — SQLAlchemy models.
- `app/schemas/` — API schemas.
- `app/llm/` — language model interface and its Ollama implementation.
- `app/repositories/` — database access.
- `app/services/` — application and domain logic.
- `app/database/` — database configuration and sessions.
- `migrations/` — Alembic migrations.
- `tests/` — integration and unit tests.
- `benchmark/` — questions to the real model of the assistant, and their scoring.

Inspect the existing implementation before introducing new abstractions or changing architectural boundaries.

## Development Commands

Install the locked dependencies with uv:

```bash
uv sync --locked --extra dev
```

Start PostgreSQL:

```bash
docker compose up -d db
```

Start the API:

```bash
uvicorn app.main:app --reload
```

Run tests:

```bash
pytest -v
```

Run lint checks:

```bash
ruff check .
```

## Database and Testing Rules

- Use `glukotracker` for local development.
- Use `glukotracker_test` for automated tests.
- Never run tests against the development database.
- Preserve the existing test transaction and rollback strategy.
- Use Alembic migrations for schema changes.
- Do not modify existing migrations unless explicitly required.

## Engineering Rules

- Follow the existing architecture and coding conventions.
- Write or update tests for behavior changes.
- Run relevant tests during implementation and all Quality Gates before completion.
- Do not introduce dependencies without a clear reason.
- After changing dependencies in `pyproject.toml`, run `uv lock` and commit `uv.lock` with it.
- Never expose credentials or secrets in source code, logs, or documentation.
- Inspect Git status before modifying files.
- Preserve all existing user changes.

## Quality Gates

Run all checks before committing completed work and before creating a Pull Request:

```bash
uv lock --check
ruff check .
ruff format --check .
mypy app tests
DB_NAME=glukotracker_test alembic upgrade head
DB_NAME=glukotracker_test alembic check
docker compose version
pytest -v
```

- PostgreSQL must be running for the Alembic and pytest commands.
- CI runs the same checks on every Pull Request and on every push to `main`.
- Work is complete only when all checks pass locally and in CI.
- Do not skip, weaken or delete tests, and do not add `noqa` or `type: ignore`, only to make a check pass.
- If a check cannot be run or fails for an unrelated reason, report it to the user.
- Ruff and mypy versions are pinned in `pyproject.toml`. Change them only as a separate task.

## Git Rules

- If the current branch is `main`, create a feature branch before making changes.
- Never implement changes directly on `main`.
- Commit changes to the feature branch.
- Push completed feature branches to the remote repository.
- Do not approve or merge Pull Requests unless explicitly authorized by the user.
- Follow the Pull Request Pipeline below.

## Pull Request Pipeline

The history of `main` is linear: no merge commits.

### Tickets

- Write ticket descriptions in Russian. Ticket titles are in English.

### Branches

- A branch is a part of the work that can be merged into `main` without breaking it. Commits that would break `main` on their own go together in one branch.
- The agent decides how to split a task into branches before creating the first one.
- A task closed by one Pull Request uses `feature/<name>`. A task with several Pull Requests numbers its branches from zero: `feature/<name>/0`, `feature/<name>/1`. Use `chore/` instead of `feature/` for maintenance.
- A branch may contain any number of commits.
- Stack a branch on the previous one if it depends on it. Otherwise start it from `main`, so that independent branches can proceed in parallel.
- Put branches that add Alembic migrations in one stack, so that there is always a single migration head.
- Start a commit title with its ticket number, if there is one: `20: Register a User with email and password`.

### Pull Requests

- Create one Pull Request for each branch when its implementation is complete.
- The base is the previous branch for a stacked branch and `main` for any other.
- Write the description in Russian. Titles, commits, code and documentation are in English.
- Never merge a Pull Request into another feature branch.

### Review and merge

1. Commit review fixes separately as `fix after remarks x1`, `fix after remarks x2`. Do not amend.
2. After the user approves the Pull Request, fold these fixes into the commits they correct. Do not squash anything else unless the user asks.
3. Rebase the branch on `main` and resolve conflicts. All its commits are kept.
4. Check that folding did not change the code, run all Quality Gates and push with `--force-with-lease`.
5. The user merges with "Rebase and merge" after CI passes.
6. Verify that the changes are in `main`. Before deleting the merged branch, retarget the next Pull Request to `main`.
7. Delete the merged branch locally and on the remote.
8. Rebase the remaining branches of the stack in order, without the commits already merged, and push them with `--force-with-lease`.

## Documentation

- Architecture overview: `docs/architecture/overview.md`