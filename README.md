# GlukoTracker AI

AI-powered glucose analytics backend. See the [architecture overview](docs/architecture/overview.md).

## Setup

Requires Python 3.12+, [uv](https://docs.astral.sh/uv/getting-started/installation/) and Docker with Compose.

1. Install the project:

   ```bash
   uv sync --locked --extra dev
   source .venv/bin/activate
   ```

   This creates `.venv` with the exact versions from `uv.lock`.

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

   If the development database has Datasets created before users existed, follow [these steps](#upgrading-a-database-with-existing-datasets) instead of the first command.

## Assistant

`POST /api/v1/datasets/{dataset_id}/ask` answers questions about a Dataset with a language model that runs locally in [Ollama](https://ollama.com). Everything else works without it: only questions that need the model get `503` while Ollama or the model is missing.

1. Install and start Ollama, then download the model (about 4 GB):

   ```bash
   ollama pull qwen3.5:4b
   ```

2. Ask a question. `timezone` is an optional IANA name, `UTC` by default:

   ```bash
   curl -X POST http://127.0.0.1:8000/api/v1/datasets/$DATASET_ID/ask \
     -H "Authorization: Bearer $TOKEN" \
     -H "Content-Type: application/json" \
     -d '{"question": "What was my average glucose last week?", "timezone": "Europe/Berlin"}'
   ```

   An answer can take a minute or longer, depending on the machine.

   Questions can be in Russian or English. For now the assistant answers questions about **the average** and **the number of measurements** of one period, such as "yesterday", "in the last 10 days", "in November" or "last night". It declines everything else, such as minimum and maximum, time in range and comparisons, which have their own endpoints.

   The model decides what is asked. The period is read twice, by the model and by the backend, and there is an answer only if both agree. Otherwise you are asked which period you mean. The model never sees a value: the backend checks its text and puts every number and date into it. The [architecture overview](docs/architecture/overview.md#7-assistant) has the details.

Optional settings, from the environment or `.env`:

| Variable | Default | Meaning |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Address of the Ollama server |
| `OLLAMA_MODEL` | `qwen3.5:4b` | Installed model that supports tools |
| `OLLAMA_THINKING` | `true` | Let the model think first: slower but more reliable. Set `false` for a model without thinking |
| `ASSISTANT_DEADLINE_SECONDS` | `120` | Time limit of a whole question, including all model calls and tools |

The API logs to standard error which stage of a question failed, without its content. See the [architecture overview](docs/architecture/overview.md#logging).

**`OLLAMA_BASE_URL` is a trust boundary.** Whoever runs that server receives the questions as written, which can contain health data, and what is calculated for them, but no calculated values. With the default address they stay on this machine. Set another one only if you trust its operator and the network in between, and use HTTPS. Proxy settings of the system are ignored for this connection.

## Development

```bash
uvicorn app.main:app --reload   # start the API
pytest -v                       # run tests, always against glukotracker_test
ruff check .                    # lint
ruff format --check .           # check formatting
mypy app tests                  # type-check
uv lock --check                 # check that uv.lock matches pyproject.toml
```

The Docker Compose tests are skipped if the Docker CLI is not installed.

GitHub Actions runs these checks on every Pull Request and on every push to `main`. It also applies the migrations to an empty test database and runs `alembic check`, which fails if a model changed without a migration.

### Dependencies

`pyproject.toml` lists the dependencies and `uv.lock` records the exact versions. CI installs the versions from `uv.lock` and fails if the two files do not match, so commit them together.

- **Add or remove a dependency:** edit `pyproject.toml`, then run `uv lock`. The other versions stay as they are.
- **Update one dependency:** `uv lock --upgrade-package fastapi`.
- **Update all dependencies:** `uv lock --upgrade`. Versions pinned in `pyproject.toml` do not change.

Then install the result with `uv sync --locked --extra dev` and run all checks.

## Benchmark of the assistant

The tests use a scripted model. The benchmark asks the real one, on synthetic data, and judges what a User would get. It is run by hand: CI has no model. It needs Ollama, the model, and PostgreSQL with the migrated test database. The development database is never used, and nothing is kept in the test database. Do not run the tests at the same time.

```bash
python -m benchmark run --model qwen3.5:9b                      # all questions, 3 times each
python -m benchmark run --only average-01 period --repeats 1    # by id or its beginning
python -m benchmark report benchmark/results/FILE.jsonl         # score again, without the model
```

- **Results** are in `benchmark/results/`, which Git ignores: one JSON line per run with everything the model said, and a report next to it. With `--output` and an existing file, an interrupted run goes on.
- **Explanations** are read by a person. `FILE.verdicts.json` has the answers of the first repeat and a checklist. Set `right` to `true` or `false`, then build the report again.
- **Questions** are in [`benchmark/questions.toml`](benchmark/questions.toml), each with its expected result. A new one needs no code, unless it is about a metric that the scoring does not know yet. Scenarios that are not done yet are expected to be refused. Those of the group `unseen` were written before the code of a scenario. Their first result, with `--only unseen` when the code is finished, shows how it does with questions that it was not made for.
- **Expected values** are calculated in `benchmark/data.py`, without the code of the application.

No run may have a wrong metric, period or value.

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

## Upgrading a database with existing Datasets

Every Dataset must have an owner. Datasets created before users existed have none, so you assign their owner by hand between two migrations. No data is lost.

A plain `alembic upgrade head` does not work here. It stops with the number of Datasets without an owner and applies nothing, not even the first migration. Follow these steps instead. An empty database does not need them.

1. Update the code, set `JWT_SECRET` (see [Setup](#setup)), install the new dependencies and apply the first migration by its id:

   ```bash
   uv sync --locked --extra dev
   alembic upgrade 8b2e6f4c1d90
   ```

2. Start the API and register:

   ```bash
   curl -X POST http://127.0.0.1:8000/api/v1/auth/register \
     -H "Content-Type: application/json" \
     -d '{"email": "you@example.com", "password": "at least 12 characters"}'
   ```

3. Assign all Datasets without an owner to that user. Write the email in lower case, as the API stores it:

   ```bash
   docker compose exec db psql -U app -d glukotracker -c "UPDATE datasets SET user_id = (SELECT id FROM users WHERE email = 'you@example.com') WHERE user_id IS NULL"
   ```

4. Apply the remaining migration:

   ```bash
   alembic upgrade head
   ```

If the email in step 3 is mistyped, `psql` still reports `UPDATE` with a row count, but the Datasets stay without an owner and step 4 fails without changing anything. Repeat step 3 with the correct email. Until a Dataset has an owner, the API answers `404` for it.

## Running several copies

Containers and volumes are named after the Compose project, which defaults to the directory name. Two clones in directories with the same name therefore share a database volume. To keep them apart, set a project name and a free port in each copy's `.env` before starting it:

```
COMPOSE_PROJECT_NAME=gluko-fresh
DB_PORT=5433
```
