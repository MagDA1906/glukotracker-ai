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

For the [assistant](#time-in-range-and-coverage), AnalyticsService also gives the percentages below and above the **Target Range**, the **Coverage** and the number of measurements inside the period. The time-in-range endpoint does not return them.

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

`POST /api/v1/datasets/{dataset_id}/ask` answers a question about one Dataset in natural language. The backend owns the data and every numeric fact: it reads from the question what it is about, computes every number and puts it into the answer. A language model chooses the tools and the values, and explains the results without seeing them. [ADR 0003](../adr/0003-llm-sees-only-aggregates.md), [ADR 0004](../adr/0004-read-periods-from-the-question.md) and [ADR 0005](../adr/0005-model-explains-facts-without-seeing-values.md) explain why.

### Request and Response

- The request is `{"question", "timezone"}`. The question is trimmed and has 1 to 1000 characters. `timezone` is an optional IANA name, `UTC` by default.
- The response is `{"answer", "tool_calls": [{"name", "arguments", "result"}]}`. The backend records `tool_calls` itself and lists only tools that ran, whatever the model claims. The list is empty only if the question was declined or asked back; an answer always comes after a tool ran.
- Each request is independent. Questions and answers are not stored.

### Structure

- `app/llm/provider.py` defines `LLMProvider`: messages and tool definitions in, a text answer or tool requests out. Its types and errors do not depend on any provider.
- `app/llm/ollama.py` implements it with Ollama's chat endpoint, without streaming and with temperature 0. Text next to tool requests is ignored.
- `app/services/assistant/` holds the [reading of questions](#reading-the-question), the instructions, the tools, the [facts](#facts), the [check of the explanation](#check-of-the-explanation) and the loop between the model and the tools. It knows only `LLMProvider`. Tools read data through AnalyticsService.

### Tools

| Tool | Arguments | Result |
|---|---|---|
| `get_dataset_data_range` | none | `first_measurement_at`, `last_measurement_at`, `measurement_count` |
| `get_statistics` | `values`: one or more of `mean`, `minimum`, `maximum`, `measurement_count` | For every [period](#periods) of the question: `start`, `end`, `first_day`, `last_day`, `timezone`, `mean`, `minimum`, `maximum`, `measurement_count`, and `compared_with` for each period after the first |
| `get_time_in_range` | `parts`: one or more of `in_range`, `below_range`, `above_range`; `units`: `percentage`, `duration` or both | For every [period](#periods) of the question: percentages and durations in, below and above the **Target Range**, see [Time in Range and Coverage](#time-in-range-and-coverage) |
| `report_unsupported_filter` | none | never runs, see [Unsupported Filters](#unsupported-filters) |

- The model chooses the values, and the backend compares this [choice](#choice-of-the-model) with the question. The result is always complete, whatever was chosen; `arguments` in `tool_calls` have the choice.
- The model cannot name a period or a limit, not even the right one: any such argument is an error. One request runs for every period of the question, so none can be left out. `tool_calls` have one entry for each period, in the order of the question.
- Results are for the client. The model gets only their [meaning](#facts).
- Times are in the time zone of the request.
- Glucose values are JSON numbers, rounded by the backend to one decimal; a half is rounded up. The times of the minimum and maximum are not given.
- With fewer than 4 measurements in the period, the result of `get_statistics` and `get_time_in_range` is only `start`, `end`, `first_day`, `last_day`, `timezone`, `measurement_count` and `insufficient_data: true`. The values are absent. This makes it harder to learn single values but does not guarantee privacy: a minimum is always one measurement, and periods can be varied between questions.
- The backend calculates the differences between periods, see [Comparisons](#comparisons).

#### Time in Range and Coverage

The result of `get_time_in_range` for an hour of which 40 minutes are covered:

```json
{
  "start": "2026-12-15T10:00:00+00:00",
  "end": "2026-12-15T11:00:00+00:00",
  "first_day": "2026-12-15",
  "last_day": "2026-12-15",
  "timezone": "UTC",
  "lower_bound": 3.9,
  "upper_bound": 10.0,
  "in_range_percentage": 50.0,
  "below_range_percentage": 12.5,
  "above_range_percentage": 37.5,
  "in_range_duration": "20 min",
  "below_range_duration": "5 min",
  "above_range_duration": "15 min",
  "coverage_percentage": 66.7,
  "covered_duration": "40 min",
  "measurement_count": 4,
  "low_coverage": true
}
```

- The calculation is the one of the [analytics module](#time-in-range): no interpolation, and a value holds until the next measurement, for at most 15 minutes. The rest of a longer gap is not covered.
- The limits are 3.9 and 10.0 mmol/L, each one separately, unless the [question names others](#reading-the-question). The applied limits are also in `arguments`. Values are compared with them exactly, and those equal to a limit are in range.
- The three percentages are shares of the covered time. **Coverage** (`coverage_percentage`) is the covered time divided by the length of the period, up to now if it has not finished. `low_coverage` is true if it is below 70% before rounding. The answer then has to state it.
- Percentages are calculated from exact durations and rounded to one decimal, so the three can add up to 99.9 or 100.1.
- Durations are text in hours and minutes without zero parts, never in days, however long they are: `51 h`, `518 h 5 min`, `0 min`. Each is rounded to whole minutes on its own, half a minute up, so the first three can differ from `covered_duration` by a minute.
- Durations count only covered time and are never scaled up to the whole period. In an answer a duration therefore always comes with the covered one. They are real elapsed time: a completely covered day on which clocks change has `23 h` or `25 h`.
- The last measurement before the period can hold into it for up to 15 minutes. It does not count towards the 4 that are needed. A period without any duration, such as `today` at 00:00, is insufficient data.
- There is no field for the time outside the **Target Range**. Asked about it, the answer gives below and above separately.

#### Comparisons

The result of `get_statistics` has the differences from every period before it in the same question, and so does that of `get_time_in_range`:

```json
"compared_with": [
  {
    "start": "2026-10-01T00:00:00+02:00",
    "end": "2026-11-01T00:00:00+01:00",
    "first_day": "2026-10-01",
    "last_day": "2026-10-31",
    "mean": {
      "difference": 1.7,
      "higher_in": {
        "start": "2026-11-01T00:00:00+01:00",
        "end": "2026-12-01T00:00:00+01:00",
        "first_day": "2026-11-01",
        "last_day": "2026-11-30"
      }
    },
    "minimum": {"difference": 0.0, "higher_in": null},
    "maximum": {
      "difference": 3.0,
      "higher_in": {
        "start": "2026-11-01T00:00:00+01:00",
        "end": "2026-12-01T00:00:00+01:00",
        "first_day": "2026-11-01",
        "last_day": "2026-11-30"
      }
    }
  }
]
```

- For `get_time_in_range` the entries are `in_range_percentage`, `below_range_percentage` and `above_range_percentage`, with differences in percentage points. Differences between durations are not given: periods differ in length and **Coverage**, so they would mislead. Asked for one, the answer gives both durations.
- `start`, `end`, `first_day` and `last_day` are those of the other period.
- `difference` is never negative. `higher_in` is the period with the higher value, and is `null` if the difference is 0.0.
- The difference is calculated from the exact values and rounded once. It can therefore differ by 0.1 from the difference between the rounded values: 6.54 and 8.25 are shown as 6.5 and 8.3, and the difference is 1.7.
- The field is absent if there is nothing to compare with. A period with too few measurements is never compared, because the difference would reveal the withheld values.
- Relative differences in percent, the spread between minimum and maximum and other derived values are not available.

#### Choice of the Model

The model decides from the words of the question which values to request. The backend reads the same from the question (see [Values](#values)) and compares the two before anything runs (`validate_requests` in `app/services/assistant/tools.py`):

- The first tools that run must together choose exactly the values of the question. If one is missing or not asked for, none of the requests runs, and the model gets an error that names it. Later requests of the same question can repeat values but not choose others.
- Reading a period only needs its words, so no model takes part in it ([ADR 0004](../adr/0004-read-periods-from-the-question.md)). Choosing what to calculate is the work of the model, and the comparison makes sure that a wrong choice is never answered.
- For a general question the model is told the summary. For any other it is only told that the question names its values, so the choice is its own. If it names a part of the time without a unit, the model is told to use percentages: this is a rule of the backend, which the words cannot tell it. In a trial it otherwise asked for both units.
- Text without any tool result is not an answer. The model is asked once to request tools; this is the same single correction as for an [explanation](#check-of-the-explanation).

### Reading the Question

The backend reads the periods, the limits of the **Target Range** and the [values](#values) from the question (`app/services/assistant/questions.py`) before the model is contacted. The wordings it knows, in Russian and English, are in `app/services/assistant/vocabulary.py`, and what they say about values is in `app/services/assistant/values.py`.

- The vocabulary is closed. Every word must belong to a period, to a limit or to the known words. Otherwise the question is not answered: an unknown word can change the period, such as "since", "until", "the first week of" or "except".
- A question in which every word is understood and none names a period is about all data.
- "Last week" and "на прошлой неделе" are the previous calendar week. "The last week", "the past week" and "за последнюю неделю" are counted back from now. The same holds for months and years.
- At most 4 periods are read, each of them once. There has to be a word such as "and" or "than" between them, or a comma between two of the same kind: "last week of last month" is neither of the two. A comparison needs both of its periods, so "higher than in November?" is not understood.
- "The previous month" next to another period, as in "compare November with the previous month", is not understood, because it is the one before that period. Next to "this month" it is.
- A year at the end of a range of dates is the year of its end. If only some of several months or dates have a year, as in "October and November 2025", the question is not understood.
- Limits are read from wordings such as "above 8", "ниже 4,5" and "between 4 and 8 mmol/L". Each has its own default, 3.9 and 10.0 mmol/L. Numbers with more than two digits before the decimals, such as 180, are not understood: they are probably in mg/dL.
- If the question is not understood, the period does not exist or has not begun, or the lower limit is not below the upper one, the backend answers itself (`app/services/assistant/replies.py`), in Russian or English, with `200` and an empty `tool_calls`. It names the first parts of the question that it did not understand and gives examples. No other period is used instead.

This makes a wrong period unlikely but not impossible, because known words can be combined in a way nobody thought of. To add a wording, add it to the vocabulary, to the wordings of values if it hints at one, and to `tests/unit/test_assistant_questions.py`, together with similar ones that must not be understood.

#### Values

Which values a question asks for follows from its words as well (`app/services/assistant/values.py`). There are three results:

- **Named**, such as "average" or "how many hours above 8". The time outside the **Target Range** is below and above. "How long", "how much time" and hours ask for a duration; percent, a share, "how often" or no unit at all for a percentage.
- **General**, if only glucose, data, a period or a comparison is named, as in "compare October and November". It gets a fixed summary: for one period the mean, the minimum, the maximum and the percentages in, below and above the **Target Range**; for several the mean and the percentage in it.
- **Unclear**, if a word hints at a value without telling which. The backend then asks back itself, like for a question that is not understood: `200`, no values, an empty `tool_calls`, and the model is not contacted.

| Unclear | Example |
|---|---|
| A percentage or a length of time of nothing | "How long in November?" |
| A range that can be the **Target Range** or from minimum to maximum | "What was my glucose range?" |
| Values that can say something about each other. Different kinds have to be joined by "and" or a comma, and a time next to an average has to be called one | "Was my average above 8?", "my average time in range" |
| High, low, above, below or outside without a limit, also next to a value that is named | "Was my sugar high?", "how long was I in range and how long above?" |
| A change within one period, or a comparison with neither two periods nor two values | "How did my sugar change in November?" |
| Parts of the time with different units | "What percent in range and how many hours below range?" |
| When something happened | "When was my highest glucose?" |
| Single measurements, a share of them or the **Coverage** | "Show my measurements", "percentage of readings above 10" |
| The **Data Range** together with a period | "When was my first measurement in November?" |
| Nothing at all | "Hello" |

A word that hints at a value is never ignored, because it would be left out of the answer unnoticed. All values of a question are given for all its periods, also in "average in October and maximum in November".

### Periods

The backend (`app/services/assistant/periods.py`) computes the bounds of each period. `tool_calls` name it like this:

| Period | Bounds |
|---|---|
| `{"period": "all_data"}` | From the first measurement to 15 minutes after the last, but not beyond now. The 15 minutes are the time a measurement is valid for |
| `{"period": "last_days", "n": 7}` | Exactly `n` × 24 hours back from now, whatever the calendar or clock changes |
| `{"period": "last_hours", "n": 12}`, `last_weeks` | Exactly `n` hours or `n` × 7 × 24 hours back from now |
| `{"period": "last_months", "n": 3}` | From the same day and time `n` months ago in the time zone of the request until now. If that month is too short, from its last day |
| `{"period": "today"}`, `yesterday` | The calendar day |
| `{"period": "this_week"}`, `previous_week` | From Monday 00:00 to the next Monday 00:00 |
| `{"period": "this_month"}`, `previous_month` | The calendar month |
| `{"period": "this_year"}`, `previous_year` | The calendar year |
| `{"period": "month", "month": 11, "year": 2026}` | That month. `year` is optional |
| `{"period": "year", "year": 2025}` | That year |
| `{"period": "dates", "start": "11-05", "end": "11-12", "year": 2026}` | From the first day to the last one, which is included. Days are `MM-DD`. `year` is optional and is the year of the start |

- Every interval is `[start, end)`. Now is captured once per request, so all tools of a question use the same one. `all_data` uses the Data Range read at the start of the request.
- `n` is a positive integer that does not reach back before the year 1.
- `arguments` in `tool_calls` hold the period of the question and the computed `start` and `end`. For `dates` these bounds replace the requested days, so `start` and `end` mean the same for every period. The result repeats these bounds, so that a client can show it on its own, and adds the `timezone` of the request. `end` is the bound that was actually used, after cutting at now. Both bounds are `null` for `all_data` if there is no measurement before now; the result is then insufficient data.
- `first_day` and `last_day` in the result are the days of the period in the time zone of the request, both included: 14 and 20 December for the week that ends at 21 December 00:00. They are `null` if the bounds are.
- An answer states the dates of every period, with the year. A period that was cut at now is stated as not finished. One counted back from now does not begin with a whole day, so its times are stated as well.

#### Unsupported Filters

Questions can only be about the periods above. Filters by time of day, such as "at night", by day of the week or by activity, such as "at work", are not supported. Such a question is declined without any tool results: values for the whole period would be for something else, and `tool_calls` are as much a part of the response as the text. In trials the model understood the question, decided to decline it and still requested statistics for the whole period, so instructions alone are not enough. There are two levels:

1. The backend looks for common Russian and English words for such filters and for clock times (`app/services/assistant/filters.py`). If it finds one, the model is not contacted.
2. Other wordings are normally [not understood](#reading-the-question) and are declined as well. If one is, the model is instructed to request `report_unsupported_filter`. This ends the question: nothing requested with it runs, and tools that ran before are left out of `tool_calls`. The instructions and the descriptions of the tools for a period both say it.

A refusal in the words of the model is no explanation of a result, so it is [rejected](#check-of-the-explanation).

- The backend words the refusal itself, in Russian if the question has Cyrillic letters and otherwise in English. When the model had to word it, it often thought until the deadline. The refusal also refers to a doctor, because a question such as "how much insulin before dinner?" is declined here too.
- The first level also declines questions in which such a word names a whole period, for example "since Monday", or is not about a period at all, for example "what is a normal fasting glucose?". Greetings such as "good evening" are ignored.

#### Calendar Rules

All periods except `all_data` and those counted back from now (`last_hours`, `last_days`, `last_weeks`, `last_months`) follow the calendar:

- Bounds are midnights in the time zone of the request, converted to UTC. A day in which clocks change therefore has 23 or 25 hours. If clocks skip midnight, the day begins when they are changed.
- A period that has not finished is cut at now.
- Without a year, the latest year is used in which the period begins no later than now. In December 2026, "November" is November 2026 and "January" is January 2026.
- `dates` whose end is before its start ends in the next year.
- A date that does not exist and a period entirely in the future are never moved. For 29 February without a year the year is chosen first; if it has no such day, it does not exist. The backend explains this in its answer, so the response is a `200`.

### Facts

The model gets the results as facts (`app/services/assistant/facts.py`): a reference and what it means, but not the value. In its text it writes the reference, and the backend puts the value there:

> Model: In November (`{p1}`) your average glucose was `{p1_mean}`. That is `{p1_mean_than_p2}` than last week (`{p2}`): then it was `{p2_mean}`.
>
> Answer: In November (1–30 November 2026) your average glucose was 7.3 mmol/L. That is 0.4 mmol/L higher than last week (7–13 December 2026): then it was 6.9 mmol/L.

`p1` to `p4` are the periods in the order of the question. An answer has to use every fact it was given:

| Reference | Inserted text | Given |
|---|---|---|
| `p1` | The dates with the year, and that the period has not finished if so. For periods counted back from now also the name, because it has a number | Always, unless an empty Dataset leaves no dates |
| `p1_mean`, `p1_in_range_percentage` and so on | The value with its unit. A duration comes with the covered duration: "51 h out of 168 h with data" | For each value of the question |
| `limits` | The limits of the **Target Range** | With any time in range that is a value |
| `p1_coverage` | The share of the period that the data covers | With a time in range, if **Coverage** is low |
| `p1_too_few` | The number of measurements, and that they are too few | Instead of the values, if there are fewer than 4 |
| `p1_mean_than_p2` | The difference with its direction, such as "0.4 mmol/L higher" | For exactly two periods with values. Not for durations and numbers of measurements |
| `p1_mean_same_as_p2` | That there is no difference | Instead of the one above, if the difference is 0.0 after rounding |
| `data_range`, `no_data` | The times of the first and the last measurement, or that there are none | If the question asks for the Data Range |

- The first period is always compared with the second. The direction comes from the exact values, also if both are the same after rounding.
- The values are those in `tool_calls`. Results that nobody asked for, such as the minimum next to the average, are in `tool_calls` only.
- Numbers, units, dates and durations are worded in Russian or English, like the question.

### Check of the Explanation

The backend checks the text before it returns it (`app/services/assistant/explanations.py`, with the words in `wordings.py`). The rules and why they exist are in [ADR 0005](../adr/0005-model-explains-facts-without-seeing-values.md):

| Rule | Rejected, for example |
|---|---|
| `references` | A reference that is unknown, malformed or missing |
| `numbers` | "In the last 7 days", "half", a unit or a percent sign after a reference |
| `names` | "The average was `{p1_maximum}`", dates or limits in the place of a value, a name without a value as in "the average was `{p1_mean}`, above the target range" |
| `periods` | A period or a time that the question does not have, a value after the name of another period, "before November", a difference that is not said of the first period compared with the second |
| `comparisons` | "Higher", "rose", "most of the time", "every", "yes" |
| `shares` | "`{p1_in_range_percentage}` of the month", "of your measurements" |
| `claims` | "Because of", "normal", "insulin", "not", a sentence without a reference |
| `language` | Letters of another script, or common words of other languages with Latin letters |

- A value is called by the last such word before it in its sentence, by one directly after it, or by the word for the value before, as in "that is". Each word names one value only, and each such word has to have its value. Only what cannot be calculated from too few measurements can be named without one.
- What stands without a value, or after the last one in its part of the sentence, can only consist of a few known words. So an addition such as "the average was `{p1_mean}`, a sign of tiredness" is rejected whatever its words are. Between two values this is not checked.
- Periods in words are found with the vocabulary that reads questions, and with Russian months and weeks in any case. Other known words for a time are rejected.
- If a rule is broken, the model gets its answer back with what is wrong and is asked once to write it again. This uses one of the 4 model calls and the same deadline.
- If the second answer breaks a rule too, or no call is left, the question ends with `502`. Nothing of the rejected answer is returned.
- Formatting such as `**` is left out, because an answer is plain text. This happens before the check (`cleaning.py`). So is a unit that repeats the one of the value directly before it, as in "`{p1_in_range_percentage}`%", and the name of a period before its own reference if the dates have the name already: "In the last 7 days (`{p1}`)" becomes "In `{p1}`". Nothing inside braces is changed. The model repeated both even after a correction. Anything that differs from the reference stays and is rejected.
- Only references, digits and the inserted values are checked exactly. Everything else depends on known words: an unusual wording can be missed, and a harmless one can be rejected. If you find one, add it to `tests/unit/test_assistant_explanations.py`, where good answers are also damaged on purpose.

### Request Flow

1. The Data Range is read. This includes the [ownership check](#dataset-ownership), so the model is never contacted about another User's Dataset.
2. A question that names an [unsupported filter](#unsupported-filters) is declined here.
3. The periods, limits and values are [read from the question](#reading-the-question). If that is not possible or not clear, the backend answers here.
4. The model receives the messages. It either answers or requests tools.
5. Requested tools run if they [fit the question](#choice-of-the-model). The model's request, the thinking that led to it and the [facts](#facts) are added to the messages, and step 4 repeats.
6. An answer is returned if a tool ran and the [explanation](#check-of-the-explanation) breaks no rule, with the values in place of the references. If one of these fails, step 4 repeats, but only once.

Without its own thinking the model starts anew after every tool. In trials it then often repeated a request whose result it already had, until its calls were used up. The thinking goes only back to the model: `ToolRequests` carries it, and it is neither in the response nor in the logs.

Each database read is its own short transaction, so no connection is held while the model works.

### Limits

- At most 4 model calls are made. Tools requested by the fourth are not run, and the question ends with `502`. A report of an [unsupported filter](#unsupported-filters) ends it with a refusal instead, in any call and whatever its arguments are.
- At most 8 tools run per question. A tool counts once for each period it runs for.
- The tools requested in one model call run all together or not at all. An unknown tool, invalid arguments in any request, a [choice](#choice-of-the-model) that does not fit the question, or more requests than the remaining allowance reject all of them.
- After a rejection the model receives an error for every request and can correct itself. Rejected requests use up a model call but no tool allowance, and do not appear in `tool_calls`.
- `ASSISTANT_DEADLINE_SECONDS` (120 by default) limits the whole question: the first read of the Data Range, waiting in Ollama's queue, all model calls and all tools. AssistantService enforces it by cancelling whatever is running, so providers need no limit of their own.
- No failed call is retried automatically.

### Privacy Boundary

- The model receives the question, the fixed summary if it is general, fixed instructions, tool definitions, the meaning of the results and, between the calls of one question, its own thinking and an answer that it has to correct. The meaning includes the direction of a comparison, whether there is too little data or none, whether **Coverage** is low and whether a period has finished.
- It receives no value, difference, share, duration, number of measurements or date of a result, and neither the Data Range nor the current time.
- The backend never gives it individual measurements as such, or identifiers or names of Users and Datasets. `dataset_id` and `user_id` are not tool parameters.
- The question is passed on as written. Names and identifiers that the User types into it do reach the model.
- Whoever runs the server at `OLLAMA_BASE_URL` receives all of this. The address is local by default, and proxy settings of the system are ignored.
- Nothing of this is logged, see [Logging](#logging). Validation errors do not repeat the question, and errors do not include provider details.
- The instructions also forbid calculations and medical advice. They guide the model but guarantee nothing. What it writes is [checked](#check-of-the-explanation).

### Errors

After `401`, `422` and `404`:

- `502` — the response is unparsable, empty or truncated, the model wrote a tool request that Ollama could not parse, the model calls are used up without an answer, the model answered without a tool result, or an answer [breaks a rule](#check-of-the-explanation) and was already corrected once or has no call left for that. Nothing of the rejected answer is returned, neither text nor `tool_calls`.
- `503` — Ollama is unreachable or does not accept a connection within 5 seconds, the model is missing, or Ollama returned another error status.
- `504` — the question exceeded `ASSISTANT_DEADLINE_SECONDS`.

Ollama reports a malformed tool request with the status 500, as it does for its own failures. OllamaProvider recognises it by the beginning of the error text, which is not logged. It knows the errors of the parsers for Qwen models. With another family of models, a malformed tool request can still be reported as `503`. A tool request that the model did not finish can come back as text with its markup, which is a `502` too. If Ollama drops it and keeps only the text before it, it cannot be told apart from an answer.

The settings are described in the [README](../../README.md#assistant). They are read by `app/api/config.py`, so Alembic does not need them. Creating the provider makes no connection, so the API starts without Ollama.

### Logging

| Message | Content |
|---|---|
| `Model call finished` | duration, prompt and output tokens |
| `Tool finished` | tool name, duration |
| `Tool requests rejected` | number of rejected requests |
| `Unsupported filter declined` | nothing else |
| `Answer rejected` | the names of the broken rules and how many messages the model got, or that there was no tool result |
| `Question answered` | duration |
| `Question failed` | stage, error type, reason, duration |

- The stage is `connection`, `timeout`, `response parsing`, `limits` (the model calls are used up), `tools` (the model answered without a result) or `explanation` (the answer breaks a rule). The reason is an error class, an HTTP status or a fixed text.
- Questions, answers, thinking, tool arguments, tool results and provider bodies are never logged. Names of unknown tools are not logged either, because the model could have put anything there.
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
- Migrations are applied before the tests, because the fixtures do not create the schema. `alembic check` then fails if the models and migrations differ.
- The job fails if Docker Compose is missing, because the Compose tests would otherwise be skipped silently.
