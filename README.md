# GlukoTracker AI

AI-powered glucose analytics backend. See the [architecture overview](docs/architecture/overview.md).

## Setup

Requires Python 3.12+ and Docker with Compose.

1. Install the project:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -e ".[dev]"
   ```

2. Create the environment file:

   ```bash
   cp .env.example .env
   ```

   `.env` is git-ignored. `change_me` is a placeholder password: replace it for any real environment.

   Generate a secret and put it in `.env` as `JWT_SECRET`:

   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

   The API signs access tokens with it and does not start without at least 32 bytes. Alembic and the tests do not need it. Use a different secret in every environment and keep it private: anyone who has it can act as any user. Changing it makes all issued tokens invalid.

3. Start PostgreSQL. It is available on `127.0.0.1` only:

   ```bash
   docker compose up -d --wait db
   ```

4. Apply the migrations to the development and test databases:

   ```bash
   alembic upgrade head
   DB_NAME=glukotracker_test alembic upgrade head
   ```

## Development

```bash
uvicorn app.main:app --reload   # start the API
pytest -v                       # run tests, always against glukotracker_test
ruff check .                    # lint
ruff format --check .           # check formatting
mypy app tests                  # type-check
```

The Docker Compose tests are skipped if the Docker CLI is not installed.

GitHub Actions runs these checks on every Pull Request and on every push to `main`. It also applies the migrations to an empty test database and runs `alembic check`, which fails if a model changed without a migration.

## Existing database volumes

PostgreSQL applies `DB_PASSWORD` and the scripts in `docker/initdb/` only when it initialises an empty volume. With an existing volume:

- **Password:** set `DB_PASSWORD` in `.env` to the password the database already has. To change that password, run the command below, enter the new one, and update `.env`:

  ```bash
  docker compose exec db psql -U app -d glukotracker -c '\password'
  ```

- **Test database:** if `glukotracker_test` does not exist, create it and then apply its migrations as in step 4:

  ```bash
  docker compose exec db createdb -U app glukotracker_test
  ```

## Running several copies

Containers and volumes are named after the Compose project, which defaults to the directory name. Two clones in directories with the same name therefore share a database volume. To keep them apart, set a project name and a free port in each copy's `.env` before starting it:

```
COMPOSE_PROJECT_NAME=gluko-fresh
DB_PORT=5433
```
