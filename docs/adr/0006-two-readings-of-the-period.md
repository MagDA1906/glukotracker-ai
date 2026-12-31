# Read the period twice, and answer only if both readings agree

The model decides what a question asks for and reads its period. The backend reads the period as well, with a vocabulary of wordings of time in Russian and English. It calculates only if both readings have the same bounds. If they differ, the model reads the question once more, without being told what the backend read. If they differ again, the **User** is asked which period is meant. This supersedes [ADR 0004](0004-read-periods-from-the-question.md).

We chose this because the closed vocabulary of ADR 0004 was safe but far too strict: every word had to be known, also those that say nothing about time. In a trial it understood 17 of 47 supported questions, and in the benchmark 42% of the questions about an average were declined needlessly. Two readings understood 44 of the same 47, with no wrong period. The trial was one run on `qwen3.5:9b`, with wordings and scoring by the author of the approach.

## Considered Options

- **Let the model alone name the period:** it read "in the mornings last month" as the whole month and "up to yesterday" as all data. The numbers in such an answer are real, so checking them cannot notice it.
- **Let the backend alone read the period and ignore other words:** it cannot tell whether a word that it does not know changes the period. The second reading is the check of the first.
- **Keep the closed vocabulary and add words:** every question of another **User** brings new ones, and none of them has to do with the period.
- **Tell the model what the backend read when they differ:** it would agree, and the second reading would be worth nothing.

## Consequences

- Words that say nothing about time are free. A known word about time that belongs to no wording of a period, such as "since" or "quarter", ends in a clarification before the model is contacted.
- A word about time that is in no list is ignored by the backend, and the question then seems to be about another period or all data. Only the reading of the model stands against it. Every such word that is found is added, with a test.
- A wrong period needs the same mistake twice, by a vocabulary and by a model. It is unlikely but not impossible, so an answer still names its period with the dates.
- The backend no longer reads from words what is to be calculated: that is the decision of the model. But the model chose the average for 15 of 18 questions such as "How was my sugar?". So it can now say that a question names no value, and otherwise has to quote the words that ask for it. The backend checks that the question has these words and that they are not only words for glucose or time. What they mean it does not check, so a wrong metric is still possible, for example if the quoted word is "highest". The answer therefore always names its metric, and the benchmark asks many questions about what is not available. Since there are two metrics (#56), a short list of words can also contradict the metric that the model chose, such as "often" for the number of measurements. It only declines and never chooses another one.
- The kinds of periods have to mean the same in the vocabulary and in the description of the tool. A new kind also needs its bounds and its name in the answer. The names of the kinds matter as much as their descriptions: with `last_weeks` and `previous_week` the model often took "last week" for the last 7 days, with `past_weeks` and `last_week` hardly ever.
- A question can need one more call of the model.
