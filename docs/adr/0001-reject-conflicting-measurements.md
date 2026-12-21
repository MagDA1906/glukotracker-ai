# Reject conflicting Glucose Measurements instead of overwriting them

A **Dataset** holds at most one **Glucose Measurement** per moment. When a measurement arrives for a moment that is already taken, an equal value is a safe retry: it succeeds and returns the stored measurement. A different value is rejected with `409 Conflict`, and in a **Bulk Ingestion** that rejects the whole request. PostgreSQL enforces the rule with a unique constraint, because a check in Python alone cannot stop two concurrent requests.

## Considered Options

- **Overwrite the stored value:** lets clients resend corrected values, but a wrong or outdated client could silently change health data, and no history would show it.
- **Skip silently:** keeps the stored value, but the client is told its value was saved when it was not.
- **Reject every repeat, equal values included:** a client that lost a response could not tell "already stored" from a real failure, so syncs would not be safely retryable.

## Consequences

- One conflicting measurement blocks its whole **Bulk Ingestion** until the client removes it, so the 409 response lists every conflict.
- Stored values cannot be corrected through the API. If that is needed, it will be a separate, explicit operation.
- Two sources that measured at the same moment with different values need separate **Datasets**.
