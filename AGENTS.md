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
- `app/repositories/` — database access.
- `app/services/` — application and domain logic.
- `app/database/` — database configuration and sessions.
- `migrations/` — Alembic migrations.
- `tests/` — integration and unit tests.

Inspect the existing implementation before introducing new abstractions or changing architectural boundaries.

## Development Commands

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
- Never expose credentials or secrets in source code, logs, or documentation.
- Inspect Git status before modifying files.
- Preserve all existing user changes.

## Quality Gates

Run all checks before committing completed work and before creating a Pull Request:

```bash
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
- Use a dedicated feature branch for each task.
- Commit changes to the feature branch.
- Push completed feature branches to the remote repository.
- Create Pull Requests targeting `main` when implementation is complete.
- Do not approve or merge Pull Requests unless explicitly authorized by the user.

## Documentation

- Architecture overview: `docs/architecture/overview.md`