# Read the period twice, and answer only if both readings agree

The model decides what a question asks for and reads its period. The backend reads the period as well, with a vocabulary of wordings of time in Russian and English. It calculates only if both readings have the same bounds. If they differ, the model reads the question once more, without being told what the backend read. If they differ again, the **User** is asked which period is meant. This supersedes [ADR 0004](0004-read-periods-from-the-question.md).

We chose this because the closed vocabulary of ADR 0004 was safe but far too strict: every word had to be known, also those that say nothing about time. In a trial it understood 17 of 47 supported questions, and in the benchmark 42% of the questions about an average were declined needlessly. Two readings understood 44 of the same 47, with no wrong period. The trial was one run on `qwen3.5:9b`, with wordings and scoring by the author of the approach.

## Considered Options

- **Let the model alone name the period:** it read "in the mornings last month" as the whole month and "up to yesterday" as all data. The numbers in such an answer are real, so checking them cannot notice it.
- **Let the backend alone read the period and ignore other words:** it cannot tell whether a word that it does not know changes the period. The second reading is the check of the first.
- **Keep the closed vocabulary and add words:** every question of another **User** brings new ones, and none of them has to do with the period.
- **Tell the model what the backend read when they differ:** it would agree, and the second reading would be worth nothing.

## Consequences

- Words that say nothing about time are free. A word about time that the vocabulary does not know still ends in a clarification, before the model is contacted.
- A wrong period needs the same mistake twice, by a vocabulary and by a model. It is unlikely but not impossible, so an answer still names its period with the dates.
- The backend no longer reads from words what is to be calculated, so it does not notice a wrong metric, such as the average for a question about the maximum. The answer always names its metric, and the benchmark asks many questions about what is not available.
- The kinds of periods have to mean the same in the vocabulary and in the description of the tool. A new one needs both.
- A question can need one more call of the model.
