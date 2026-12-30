# Read periods from the question and answer only if every word is understood

**Superseded by [ADR 0006](0006-two-readings-of-the-period.md).**

The backend reads the periods and the limits of the **Target Range** from the question, with a closed vocabulary of Russian and English wordings. The model chooses only what to calculate; its tools take neither periods nor limits. If any word of the question is unknown, or known words do not fit together, the backend gives no numbers and asks the **User** to put the question differently. This replaces the part of [ADR 0003](0003-llm-sees-only-aggregates.md) in which the model names the period.

We chose this because a wrong period gives a plausible answer that nobody notices. In a benchmark of 100 questions, `qwen3.5:9b` read "с начала месяца" as all data or the whole year in 6 of 10 runs. All numbers in those answers were real, so checking the numbers could not help.

## Considered Options

- **Better tool descriptions or a larger model:** makes the mistake rarer, but it stays unnoticed when it happens.
- **Let the model name the period and compare it with the question:** the backend has to read the question anyway, and a correct reading then has to be explained to the model.
- **Look only for words that make a period doubtful:** answers more questions. In a trial 12 of 50 new wordings passed with a wrong period, such as "за полгода" as all data, because nobody had thought of the word.

## Consequences

- Questions with unusual words are declined although a person would understand them. New wordings are added to the vocabulary, with a test.
- Only Russian and English questions can be answered.
- A wrong period is unlikely but not impossible: known words can be combined in a way nobody thought of. So an answer still names its period, and `tool_calls` show it.
- The model cannot leave out a period of a comparison, because one request runs for all of them.
