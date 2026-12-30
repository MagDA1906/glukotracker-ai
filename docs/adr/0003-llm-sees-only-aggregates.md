# Give the LLM only aggregates and let the backend compute periods and numbers

The assistant answers questions about a **Dataset** with a language model that picks tools and explains their results. The model receives only permitted aggregates and metadata, such as statistics, **Time in Range** and the **Data Range** (since [ADR 0005](0005-model-explains-facts-without-seeing-values.md) only what they mean, without the values). It names a period symbolically ("November", "last 7 days"; since [ADR 0004](0004-read-periods-from-the-question.md) the backend reads it from the question instead), and the backend computes its bounds and every number. The backend never gives it individual **Glucose Measurements** as such, or the identifiers or names of **Users** and **Datasets**. We chose this because glucose values are health data, and because in our trials a small local model picked the wrong year and read "last week" in two ways.

## Considered Options

- **Send the measurements to the model:** needs no tools, but exposes raw health data, and the model would do the arithmetic.
- **Let the model compute the dates:** a simpler tool contract, but a wrong period produces a plausible answer that nobody notices.

## Consequences

- A question that no tool or supported period covers cannot be answered until the backend supports it.
- Aggregates can still reveal single values: a minimum is one measurement. With too few measurements in a period the values are withheld. This lowers the risk but does not guarantee privacy, because periods and limits can be varied between questions.
- The question is passed on as written, so anything the **User** types into it, including names and identifiers, reaches the model.
- Whoever runs the model server receives the questions and what was calculated for them, but since ADR 0005 no values. Its address is a trust boundary, local by default.
- Changing this approach means revising both the tool contracts and the privacy model.
