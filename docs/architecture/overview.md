# Architecture Overview

## 1. System Overview

GlukoTracker AI is an AI-powered glucose analytics backend.

The application exposes an HTTP API using FastAPI and stores glucose measurements in PostgreSQL.

The backend uses an asynchronous SQLAlchemy architecture.

## 2. Architectural Style

The application follows a layered architecture:

- API layer — HTTP endpoints, request validation and response mapping.
- Service layer — application workflows and business logic.
- Repository layer — database queries and persistence access.
- Model layer — SQLAlchemy database entities.
- Schema layer — API request and response contracts.

Dependencies generally flow from API to services, from services to repositories, and from repositories to database models.

## 3. Application Structure

- `app/api/` — HTTP API and dependency injection.
- `app/services/` — application and domain logic.
- `app/llm/` — language model interface and its Ollama implementation.
- `app/repositories/` — database access.
- `app/models/` — SQLAlchemy entities.
- `app/schemas/` — API schemas.
- `app/database/` — database engine and session configuration.
- `migrations/` — Alembic database migrations.
- `tests/` — integration and unit tests.
- `benchmark/` — questions to the real model of the assistant, and their scoring.

## 4. Analytics Module

Analytics is organized as a separate service module.

### Request Flow

1. The API router receives an analytics request.
2. The router validates request parameters and resolves the AnalyticsService dependency.
3. AnalyticsService verifies that the requested Dataset belongs to the current User, using the [check shared by all services](#dataset-ownership).
4. The service retrieves the required glucose measurements through repositories.
5. Pure calculation functions process the measurement data.
6. The API returns the result using the corresponding response schema.

### Calculation Design

Calculation functions are independent of HTTP and database infrastructure.

They receive measurement data and parameters and return immutable dataclass results.

### Time in Range

The Time in Range calculation:

- Uses measurement timestamps and glucose values.
- Accounts for the last measurement before the requested period.
- Limits the duration attributed to a measurement using `max_gap`.
- Classifies valid time as below, in range, or above the configured glucose thresholds.
- Calculates the percentage of valid time spent in range.

The default `max_gap` is 15 minutes.

For the [assistant](#7-assistant), AnalyticsService also gives the percentages below and above the **Target Range**, the **Coverage** and the number of measurements inside the period. The time-in-range endpoint does not return them.

## 5. Bulk Ingestion

`POST /api/v1/datasets/{dataset_id}/measurements/bulk` adds several glucose measurements to one Dataset as a single all-or-nothing operation.

### Request and Response

- The request body is `{"measurements": [...]}`; each item uses the same validation rules as the single-measurement endpoint (`GlucoseMeasurementCreate`).
- The list must contain between 1 and 2000 items. 2000 covers one day of one-minute CGM measurements (1440) with margin; clients with a larger backlog split it into several requests, each of which is atomic on its own.
- The response is `201` with `{"measurements": [...]}` of `GlucoseMeasurementResponse`, in request order.
- Errors: invalid body (empty, too long, any invalid item) → `422` with the item index in `loc`; unknown or another User's Dataset → `404` with `{"detail": "Dataset not found"}`. Body validation runs first, so an invalid body for such a Dataset returns `422`.
- Repeated and conflicting measurements follow the rule below, as in the single-measurement endpoint.

### One Measurement per Moment

A Dataset has at most one measurement per moment (`measured_at` as an instant, whatever its time zone). The rule is the same for single create and Bulk Ingestion, between requests and inside one request:

- New moment → the measurement is created.
- Same moment, same value → `201` with the stored measurement; nothing is written. A request whose response was lost can be sent again.
- Same moment, different value → `409`, and nothing from the request is stored. The body is `{"detail": "Measurement conflicts with an existing value", "conflicts": [...]}`. It lists every conflict with `index` (bulk only), `measured_at`, `value` and `existing_value`.

Errors are checked in the order `422`, `404`, `409`, after [authentication](#error-order).

The unique constraint on `(dataset_id, measured_at)` guarantees the rule for concurrent requests. Measurements are inserted with `INSERT … ON CONFLICT DO NOTHING`, and only then compared with what is stored. A check before the insert would not be safe. See [ADR 0001](../adr/0001-reject-conflicting-measurements.md) for why conflicts are not overwritten.

### Client Notes

- `value` is serialized as a decimal string (e.g. `"5.40"`), not a JSON number.
- `created_at` includes fractional seconds; ISO 8601 parsers must accept them (e.g. `ISO8601DateFormatter` with `.withFractionalSeconds` on iOS).

## 6. Users and Authentication

A User is a registered person who owns Datasets. `datasets.user_id` references the owner and is `NOT NULL`, so the database guarantees that every Dataset has one. The migration that adds this constraint fails while a Dataset has no owner; [ADR 0002](../adr/0002-require-manual-owner-for-existing-datasets.md) explains why, and the [README](../../README.md#upgrading-a-database-with-existing-datasets) describes the upgrade. The foreign key is `ON DELETE RESTRICT`, so a User who owns Datasets cannot be deleted.

### Registration

`POST /api/v1/auth/register` accepts `{"email", "password"}` and returns `201` with `id`, `email` and `created_at`.

- Email: surrounding whitespace is removed, the format is validated and the whole address is lowercased.
- Password: 12 to 128 characters, no composition rules, never trimmed or changed.
- Errors: invalid body → `422`; taken email → `409` with `{"detail": "Email is already registered"}`.
- Validation errors of the authentication endpoints omit `input`, which FastAPI includes by default, because it can contain the password. `PrivateInputRoute` in `app/api/routes.py` does this.

The unique constraint on `email` decides who gets an address. The User is inserted with `INSERT … ON CONFLICT DO NOTHING`, so simultaneous registrations give one `201` and one `409`.

### Password Storage

- Only an Argon2id hash is stored, made by `argon2-cffi` with its default parameters. The hash contains its own salt and parameters.
- Hashing and verification run in a worker thread, so they do not block the event loop.
- No database transaction is open meanwhile: registration hashes before its transaction starts, login verifies after its transaction has ended.

### Login

`POST /api/v1/auth/login` accepts `{"email", "password"}` and returns `200` with `{"access_token", "token_type": "bearer", "expires_in": 3600}`.

- The email is normalised as at registration. Only the maximum password length is checked.
- An unknown email and a wrong password give the same `401` with `{"detail": "Invalid email or password"}`. For an unknown email the password is verified against a dummy hash with the same parameters, to reduce the difference in response time.

### Access Tokens

- An access token is a JWT signed with HS256 and valid for 60 minutes. Its claims are `sub` (the User id), `iat` and `exp`, all required. It cannot be revoked earlier.
- Clients send it as `Authorization: Bearer <token>`.
- All Dataset, measurement and analytics routers depend on `get_current_user`. Registration, login, the health checks and the API documentation are public. A test walks the OpenAPI schema and fails if any other operation works without a token.
- Every token problem, including a User who no longer exists, gives the same `401` with `{"detail": "Not authenticated"}` and `WWW-Authenticate: Bearer`.
- `get_current_user` reads the User in its own short transaction. It ends before the service starts, because services open their own transaction on the same session.

### Dataset Ownership

Only its owner can access a Dataset, its measurements and its analytics.

- The owner of a new Dataset is always the authenticated User. The endpoint passes the User's id to the service as a separate argument. A `user_id` in the request body is ignored, like any other unknown field, and ownership sent by a client is never trusted.
- Every service that works with an existing Dataset calls `get_owned_dataset` in `app/services/datasets.py`. It looks the Dataset up by id and owner together. New features must use it too.
- Another User's Dataset and an unknown one give the same `404` with `{"detail": "Dataset not found"}`, so the response does not reveal that a Dataset exists. The same applies to a Dataset without an owner, which can exist only during the upgrade.
- `get_owned_dataset` raises `DatasetNotFoundError`. One application-level handler in `app/api/errors.py` turns it into this response, so endpoints do not catch it. Errors whose response depends on the endpoint, such as a measurement conflict, are still mapped in the endpoint.
- `DatasetResponse` does not include the owner: it is always the caller.

### Error Order

Errors are checked in the order `401`, `422`, `404`, `409`. The exception is a body that is not valid JSON: FastAPI parses it first, so it gives `422` even without a token.

## 7. Assistant

`POST /api/v1/datasets/{dataset_id}/ask` answers a question about one Dataset in natural language. The backend owns the data and every numeric fact: it checks the period, computes every number and puts it into the answer. A language model decides what the question asks for, and explains the result without seeing it. [ADR 0003](../adr/0003-llm-sees-only-aggregates.md), [ADR 0005](../adr/0005-model-explains-facts-without-seeing-values.md) and [ADR 0006](../adr/0006-two-readings-of-the-period.md) explain why.

The assistant is built one scenario at a time. For now it answers questions about **the average** and **the number of Glucose Measurements** of one period, and declines all others. The other calculations of the [analytics module](#4-analytics-module) are available through their own endpoints.

### Request and Response

- The request is `{"question", "timezone"}`. The question is trimmed and has 1 to 1000 characters. `timezone` is an optional IANA name, `UTC` by default.
- The response is `{"answer", "tool_calls": [{"name", "arguments", "result"}]}`. The backend records `tool_calls` itself and lists only what ran, whatever the model claims. The list is empty only if the question was declined or asked back; an answer always comes after a calculation.
- A refusal and a clarification are both a `200` with an empty `tool_calls`.
- Each request is independent. Questions and answers are not stored.

### Request Flow

1. The Data Range is read. This includes the [ownership check](#dataset-ownership), so the model is never contacted about another User's Dataset.
2. The backend [looks for the period](#reading-the-period) in the question. If it is not clear or does not exist, the backend asks back here, without the model.
3. The model gets the question and calls exactly one [tool](#tools). If it declines, the backend words the refusal.
4. The bounds of both readings of the period are compared. If they are the same, the metric is calculated: the average with its **Coverage**, or the number of measurements.
5. The model gets the result as [facts](#facts) and explains it.
6. The explanation is [checked](#check-of-the-explanation) and returned with the values in place of the references.

Steps 3 and 5 can each be corrected once, so at most 4 calls of the model are made:

| The model | Correction | If it does not help |
|---|---|---|
| names another period | It is told that the period does not fit, but not what the backend read | The **User** is asked which period is meant |
| calls no tool, an unknown one, several different ones or one with invalid arguments | It is told what is wrong | `502` |
| writes an explanation that breaks a rule, or requests a tool again | It is told what is wrong | `502` |

Each database read is its own short transaction, so no connection is held while the model works. The thinking of the model goes back to it with the next call, because without it the model starts anew: `ToolRequests` carries it, and it is neither in the response nor in the logs.

### Structure

- `app/llm/provider.py` defines `LLMProvider`: messages and tool definitions in, a text answer or tool requests out. Its types and errors do not depend on any provider.
- `app/llm/ollama.py` implements it with Ollama's chat endpoint, without streaming and with temperature 0. Text next to tool requests is ignored.
- `app/services/assistant/` knows only `LLMProvider`, and reads data through AnalyticsService:

| Module | Content |
|---|---|
| `service.py` | The flow above |
| `questions.py`, `vocabulary.py`, `filters.py` | The backend's reading of the period, and the words for only some of the time or of the measurements |
| `periods.py`, `period_names.py` | The kinds of periods, their bounds, and their names in a text |
| `instructions.py`, `tools.py` | What the model is told and can request |
| `facts.py` | The meaning of a result for the model, and its values in words |
| `cleaning.py`, `explanations.py`, `wordings.py` | The check of the explanation |
| `replies.py` | Refusals and clarifications |
| `errors.py`, `text.py` | Errors that end a question, and what the modules share |

### Tools

| Tool | Arguments |
|---|---|
| `analyze_period` | `metric`: `average`, `measurement_count`, or `not_named` if the question does not say which value it wants; `metric_words`: the words of the question that ask for it; `period`: a [kind](#periods) and what belongs to it |
| `decline` | `reason`: `other_calculation`, `several_questions`, `part_of_the_time`, `unclear_period`, `medical` or `off_topic` |

- A `decline` is final, also next to an analysis or with an unknown reason. Any metric but `average` and `measurement_count` is declined as `other_calculation`. The same analysis requested twice counts as one.
- `metric_words` have to stand in the question and to be more than words for glucose or time. Otherwise the question is declined: for "How is my sugar?" there is nothing to quote. If they are empty, or do not say what is counted, as «сколько» alone, the model can request the analysis once more. The backend does not check what the words mean. The answer always says what its value is, and the [benchmark](../../README.md#benchmark-of-the-assistant) asks many questions about other values.
- `measurement_count` is the number of **all** measurements of the period. The backend declines a choice that the words of the question contradict, as `other_calculation`: the number of measurements if there is a word for only some of them ("high", "in range", "missed"), for how often ("often", "regularly") or for another value ("average"), and the average if a number of measurements is asked for ("the average number of tests", "my average, and how many readings"). The model chose the number for "How often do I test?". The words are in `filters.py`. They only take answers away and never decide what is asked, and they are not complete: any other word is only noticed by the model. "Per day" and "how many days" are asked back already when the period is [read](#reading-the-period).
- `past_years` is only for the model and becomes `past_months`. A month or a year without its number, as the model chooses it for «за год», is one counted back from now as well. Like every period it has to agree with the reading of the backend.
- The backend words every refusal, in Russian if the question has Cyrillic letters and otherwise in English. It says what is available and gives an example.

`tool_calls` show the analysis that ran, for example:

```json
{
  "name": "analyze_period",
  "arguments": {
    "metric": "average",
    "period": {"kind": "month", "month": 11},
    "start": "2026-11-01T00:00:00+01:00",
    "end": "2026-12-01T00:00:00+01:00"
  },
  "result": {
    "start": "2026-11-01T00:00:00+01:00",
    "end": "2026-12-01T00:00:00+01:00",
    "first_day": "2026-11-01",
    "last_day": "2026-11-30",
    "timezone": "Europe/Berlin",
    "measurement_count": 2880,
    "average": 7.3,
    "coverage_percentage": 100.0,
    "low_coverage": false
  }
}
```

- `period` is the reading of the backend. `start` and `end` are the bounds that were used, after cutting at now, in the time zone of the request. They are `null` for all data if there is no measurement before now.
- `first_day` and `last_day` are the days of the period, both included.
- Glucose values are JSON numbers, rounded by the backend to one decimal; a half is rounded up.
- `coverage_percentage` is the **Coverage** of the [analytics module](#time-in-range), for the period up to now if it has not finished. `low_coverage` is true if it is below 70% before rounding.
- For an average of fewer than 4 measurements the fields after `measurement_count` are absent and `insufficient_data` is `true`. This makes it harder to learn single values but does not guarantee privacy, because periods can be varied between questions.
- For the metric `measurement_count` the result ends with `measurement_count`. Any number is an answer, also 0. The **Coverage** and the 4 measurements are about how reliable an average is, so neither belongs to it.

### Reading the Period

The backend looks for the period with the wordings in `app/services/assistant/vocabulary.py`:

- Words that say nothing about time are ignored. A question without any known word about time is about all data. The backend cannot notice a word about time that is in no list: only the reading of the model stands against it.
- If a word is left that says something about time, such as "since", "quarter" or "beginning", or a number, the period is not clear. The backend names these words and asks for one exact period. It never uses another period instead.
- More than one period, and a comparison with a period, are not possible yet. Neither is a limit, as in "was my average above 8?" or "how many readings were above 10?".
- "Last week" and "на прошлой неделе" are the previous calendar week. "The last week", "за неделю" and "за последнюю неделю" are counted back from now. The same holds for months and years. "За день" is today, "за сутки" the last 24 hours.
- A night is from 00:00 to 06:00. "Last night", «ночью» and «прошлой ночью» are the night of today, «ночью 5 ноября» that of 5 November and «в ночь с 5 на 6 ноября» that of 6 November. «Вчера ночью» can be either of two nights, so it is asked back.
- The year at the end of a range of dates is the year of its end.
- Data cannot be selected by time of day, day of the week, meals or activities: "every night in November", "on weekends", "after lunch". The common words for them are in `filters.py`. The refusal also refers to a doctor, because "how much insulin before dinner?" is declined here too. Greetings such as "good evening" are ignored.

The model reads the period independently, from the description of the kinds in its tool. Bounds are compared, not wordings, so "48 hours" and "2 days" agree. A new wording needs a test in `tests/unit/test_assistant_questions.py`, together with similar ones that must stay unclear.

### Periods

`app/services/assistant/periods.py` computes the bounds:

| Period | Bounds |
|---|---|
| `{"kind": "all_data"}` | From the first measurement to 15 minutes after the last, but not beyond now. The 15 minutes are the time a measurement is valid for |
| `{"kind": "past_hours", "n": 12}`, `past_days`, `past_weeks` | Exactly `n` hours, `n` × 24 hours or `n` × 7 × 24 hours back from now, whatever the clock changes |
| `{"kind": "past_months", "n": 3}` | From the same day and time `n` months ago in the time zone of the request until now. If that month is too short, from its last day |
| `{"kind": "today"}`, `yesterday` | The calendar day |
| `{"kind": "night"}`, or with `"day": "11-05"` and `year` | From 00:00 to 06:00 of today or of that day |
| `{"kind": "this_week"}`, `last_week` | From Monday 00:00 to the next Monday 00:00 |
| `{"kind": "this_month"}`, `last_month` | The calendar month |
| `{"kind": "this_year"}`, `last_year` | The calendar year |
| `{"kind": "month", "month": 11, "year": 2026}` | That month. `year` is optional |
| `{"kind": "year", "year": 2025}` | That year |
| `{"kind": "dates", "start": "11-05", "end": "11-12", "year": 2026}` | From the first day to the last one, which is included. Days are `MM-DD`. `year` is optional and is the year of the start |

- Every interval is `[start, end)`. Now is captured once per request. `all_data` uses the Data Range read at the start of the request.
- `n` is a positive integer that does not reach back before the year 1.
- An answer states the dates of its period, with the year, and the hours if it is not made of whole days. A period that was cut at now is stated as not finished.

#### Calendar Rules

All periods except `all_data` and those counted back from now (`past_hours`, `past_days`, `past_weeks`, `past_months`) follow the calendar:

- Bounds are local times in the time zone of the request, converted to UTC. A day in which clocks change therefore has 23 or 25 hours, and such a night 5 or 7. If clocks skip midnight, the day begins when they are changed.
- A period that has not finished is cut at now.
- Without a year, the latest year is used in which the period begins no later than now. In December 2026, "November" is November 2026 and "January" is January 2026.
- `dates` whose end is before its start ends in the next year.
- A date that does not exist and a period entirely in the future are never moved. For 29 February without a year the year is chosen first; if it has no such day, it does not exist. The backend explains this in its answer, so the response is a `200`.

### Facts

The model gets the result as facts (`app/services/assistant/facts.py`): a reference and what it means, but not the value. In its text it writes the reference, and the backend puts the value there:

> Model: In November (`{period}`) your average glucose was `{average}`. The data covers only `{coverage}` of the period.
>
> Answer: In November (1–30 November 2026) your average glucose was 7.3 mmol/L. The data covers only 33.3% of the period.

An answer has to use every fact it was given:

| Reference | Inserted text | Given |
|---|---|---|
| `period` | The dates with the year, and that the period has not finished if so. Also the name of the period if it has a number, as in "the last 7 days" | Always, unless an empty Dataset leaves no dates |
| `average` | The average with its unit | For an average, with at least 4 measurements |
| `measurement_count` | The number of measurements with its noun, such as "2880 measurements" | For the number of measurements |
| `coverage` | The share of the period that the data covers | Next to an average, if **Coverage** is low |
| `too_few` | The number of measurements. The answer has to say that they are too few | Instead of the average |

The meaning of `period` also tells the model how to write its name, such as `last week ({period})`. The inserted text is in the language of the question.

### Check of the Explanation

The backend checks the text before it returns it (`app/services/assistant/explanations.py`, with the words in `wordings.py`). The rules and why they exist are in [ADR 0005](../adr/0005-model-explains-facts-without-seeing-values.md). Those for percentages of the covered time and for several periods come back with their scenarios:

| Rule | Rejected, for example |
|---|---|
| `references` | A reference that is unknown, malformed or missing |
| `numbers` | "In the last 7 days", "half", a unit or a percent sign after a reference |
| `names` | "The maximum was `{average}`", "your level was `{measurement_count}`", dates in the place of a value, a name without a value as in "the average was `{average}`, above the target range" |
| `periods` | A period or a time that the question does not have, "before November" |
| `comparisons` | "Higher", "rose", "most of the time", "every", "yes" |
| `claims` | "Because of", "normal", "insulin", "not", a sentence without a reference, "only" next to the number of measurements |
| `language` | Letters of another script, or common words of other languages with Latin letters |

- A value is called by the last such word before it in its sentence, by one directly after it, or by the word for the value before, as in "that is". Each word names one value only, and each such word has to have its value. Only the average can be named without one, if there are too few measurements for it. "The data covers" needs a low **Coverage** that was given.
- Apart from the names of values and periods, an answer can only consist of a few plain words (`PLAIN_WORD`). So an addition such as "a perfect `{average}`", "part of last week" or "a sign of tiredness" is rejected whatever its words are. The other rules find what can be said wrongly with allowed words, and tell the model more exactly what to change.
- Periods in words are found with the vocabulary that reads questions, and with Russian months and weeks in any case. Other known words for a time are rejected.
- If a rule is broken, the model gets its answer back with what is wrong and is asked once to write it again. This uses the same deadline.
- If the second answer breaks a rule too, the question ends with `502`. Nothing of the rejected answer is returned.
- What is certain is repaired before the check (`cleaning.py`), because the model repeated it after a correction. Everything else stays and is rejected:
  - Formatting such as `**` is left out, because an answer is plain text.
  - A unit that repeats the one of the value directly before it is left out, as in "`{coverage}`%".
  - If the model names the period of the question but leaves out its reference, the reference is added: "In November" becomes "In November (`{period}`)". The model often repeats the words of the question, such as "in the last 48 hours", and did so again after a correction. The name is compared with the period, including its numbers.
  - A name with a number gives way to the reference, which has the name already: "In the last 7 days (`{period}`)" becomes "In `{period}`". A preposition that is then doubled is left out.
  - The name of a kind, such as `past_months`, gives way to the reference too. After `{too_few}` and `{measurement_count}`, which are "2 measurements", another noun such as "measurements" or "readings" is left out. So is «всего» directly before the second, because it can mean "only".
  - "In last week" becomes "Last week". About a period counted back from now, "for last week" becomes "for the last week", which is its name, and «за прошлый месяц» becomes «за последний месяц».
- References, digits, the inserted values and the list of plain words are exact. The other rules depend on known words, and a harmless wording can be rejected. If you find one, add it to `tests/unit/test_assistant_explanations.py`, where good answers are also damaged on purpose.

### Limits

- At most 4 model calls are made: 2 to choose and 2 to explain. A question runs one calculation.
- `ASSISTANT_DEADLINE_SECONDS` (120 by default) limits the whole question: every database read, waiting in Ollama's queue and all model calls. AssistantService enforces it by cancelling whatever is running, so providers need no limit of their own.
- No failed call is retried automatically.

### Privacy Boundary

- The model receives the question, fixed instructions, tool definitions, the meaning of the results and, between the calls of one question, its own thinking and an answer that it has to correct. The meaning includes whether there is too little data, whether **Coverage** is low and whether the period has finished.
- It receives no value, share, number of measurements or date of a result, and neither the Data Range nor the current time. It is not told what the backend read from the question before it has read it itself.
- The backend never gives it individual measurements as such, or identifiers or names of Users and Datasets. `dataset_id` and `user_id` are not tool parameters.
- The question is passed on as written. Names and identifiers that the User types into it do reach the model.
- Whoever runs the server at `OLLAMA_BASE_URL` receives all of this. The address is local by default, and proxy settings of the system are ignored.
- Nothing of this is logged, see [Logging](#logging). Validation errors do not repeat the question, and errors do not include provider details.
- The instructions also forbid calculations and medical advice. They guide the model but guarantee nothing. What it writes is [checked](#check-of-the-explanation).

### Errors

After `401`, `422` and `404`:

- `502` — the response is unparsable, empty or truncated, the model wrote a tool request that Ollama could not parse, or the model made no usable tool request or explanation, also after its [correction](#request-flow). Nothing of the rejected answer is returned, neither text nor `tool_calls`.
- `503` — Ollama is unreachable or does not accept a connection within 5 seconds, the model is missing, or Ollama returned another error status.
- `504` — the question exceeded `ASSISTANT_DEADLINE_SECONDS`.

Ollama reports a malformed tool request with the status 500, as it does for its own failures. OllamaProvider recognises it by the beginning of the error text, which is not logged. It knows the errors of the parsers for Qwen models. With another family of models, a malformed tool request can still be reported as `503`. A tool request that the model did not finish can come back as text with its markup, which is a `502` too. If Ollama drops it and keeps only the text before it, it cannot be told apart from an answer.

The settings are described in the [README](../../README.md#assistant). They are read by `app/api/config.py`, so Alembic does not need them. Creating the provider makes no connection, so the API starts without Ollama.

### Logging

| Message | Content |
|---|---|
| `Model call finished` | duration, prompt and output tokens |
| `Tool finished` | tool name, duration |
| `Choice rejected` | that there was no tool, an invalid request or another period |
| `Question declined` | the reason of the model, or the class of the backend's own finding |
| `Answer rejected` | the names of the broken rules and how many messages the model got, or that it requested a tool again |
| `Question answered` | duration |
| `Question failed` | stage, error type, reason, duration |

- The stage is `connection`, `timeout`, `response parsing`, `tools` (the model made no usable request) or `explanation` (the answer breaks a rule). The reason is an error class, an HTTP status or a fixed text.
- Questions, their words and periods, answers, thinking, tool arguments, tool results and provider bodies are never logged. Names of unknown tools are not logged either, because the model could have put anything there.
- Errors of the HTTP client can quote the response. Only their type is kept, and debug messages of `httpcore` are switched off.
- `app/api/logs.py` sends messages of the application to standard error from level `INFO`, unless whoever starts the API has configured logging.

## 8. Database

PostgreSQL is used as the persistent storage layer.

SQLAlchemy provides asynchronous database access.

Alembic manages database schema migrations.

Development and automated tests use separate databases:

- `glukotracker` — local development.
- `glukotracker_test` — automated tests. The test run stops if the engine points to any other database.

### Connection Settings

- The connection is configured with `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` and `DB_NAME`. They are read from the environment, then from `.env` in the repository root.
- `DB_PASSWORD` has no default: the application, Alembic and Docker Compose fail without it.
- Docker Compose publishes PostgreSQL on `127.0.0.1` only.
- Setup steps are in the [README](../../README.md).

### Signing Secret

`JWT_SECRET` is read from the environment, then from `.env`, by `app/api/config.py`. It has no default, and the API does not start if it is shorter than 32 bytes. Only the API imports this module, so Alembic runs without the secret.

### Transaction Management

- The service layer owns the transaction boundary: each write workflow opens exactly one `async with session.begin()`.
- Repositories add and flush, or execute statements; they never commit or begin transactions.
- All reads that a write depends on (e.g. the Dataset ownership check) happen inside that same transaction block. Service write methods must not call other service write methods, to avoid nested `begin()` calls.
- Bulk ingestion follows this rule: the Dataset check and all inserts run in one transaction, so a failure leaves no partially stored measurements.

## 9. Testing

The project has two main test levels:

- Integration tests — API endpoints and database interactions.
- Unit tests — isolated business and analytics calculations.

Configuration tests complement them: connection settings, the signing secret and the assistant settings are loaded in a separate process, and `compose.yaml` is validated with `docker compose config` without starting containers.

The `client` fixture is authenticated as a User, `other_client` as another one, and `anonymous_client` has no token. Their Users are inserted directly, but the tokens are real and `get_current_user` is never overridden. The tests set their own random `JWT_SECRET` before importing the application.

No test contacts a real model. Tests of the assistant use the HTTP API with a scripted `LLMProvider` from the `use_provider` fixture, and `OllamaProvider` is tested with mocked HTTP responses.

The real model is measured by a [benchmark](../../README.md#benchmark-of-the-assistant) that is run by hand. It asks through the HTTP API and judges the answer and `tool_calls` with its own calculations, so it notices a mistake that the check of the backend shares. Its scoring is tested without a model, also with answers that are damaged on purpose. Each question is asked several times, because the answers differ between runs although the temperature is 0.

The integration test fixture uses a transaction that is rolled back after each test. Some tests do not use it:

- Concurrency tests need two real connections. They commit, and delete their own rows afterwards.
- Migration tests run Alembic on their own connection, inside a transaction that is rolled back. `migrations/env.py` accepts that connection through `config.attributes["connection"]`. They check that existing rows survive, that the mandatory owner is refused while a Dataset has none, and that an empty database upgrades to head in one step.
- The tests of the `ON DELETE RESTRICT` rule and of the failed User lookup work on their own database session and never commit.

### Continuous Integration

GitHub Actions runs linting, the format check, type checks, migrations and all tests in one job, on every Pull Request and on every push to `main`.

- PostgreSQL 17 runs as a service container with only the `glukotracker_test` database. Its password is a throwaway value, so no secrets are needed.
- Dependencies are installed with uv, in the exact versions from `uv.lock`. The job fails if that file does not match `pyproject.toml`.
- Migrations are applied before the tests, because the fixtures do not create the schema. `alembic check` then fails if the models and migrations differ.
- The job fails if Docker Compose is missing, because the Compose tests would otherwise be skipped silently.
