# The model explains facts without seeing their values, and the backend inserts them

The backend owns the data and every numeric fact. The language model does the work that needs language: it chooses what to calculate and explains the results. It gets the results as facts, each with a reference such as `{average}` and a meaning, but without the value. It writes the reference where the value belongs, and the backend checks the text and puts the value there. This changes the part of [ADR 0003](0003-llm-sees-only-aggregates.md) in which the model sees the aggregates.

We chose this because right data could still be explained wrongly. In a benchmark of 100 questions `qwen3.5:9b` called 15.3% less than 14.8%. Both numbers and their difference were real, so a check that every number exists in a result accepted it. A reference tells the backend what is said, not only that a number exists.

An answer is returned only if all of these hold. Otherwise the model corrects it once, and after that the question ends with an error:

1. Every reference was given for this question, and all of them are used.
2. The text has no number of its own, neither in digits nor in words.
3. Each value is called what it is, and no value is named that is not there: the model cannot know whether an average is above the **Target Range**. The dates stand next to the name of their period, and the limits next to the **Target Range**.
4. Every period named in words is one of the question, and each value stands after its own.
5. The model states no difference, direction or amount itself.
6. A percentage of the covered time is not called one of the period.
7. There is no reason, evaluation, diagnosis or advice, and no sentence or addition without a reference.
8. The answer is in the language of the question.

## Considered Options

- **Let the backend write the answers from templates:** needs no check, but leaves the model nothing to explain. Learning to build a reliable system around a model is a goal of this project.
- **Show the values and check the numbers:** what we had. It does not notice a real number with a wrong meaning. In a trial it also led to fewer accepted answers than hiding the values.
- **Let a second model judge the answer:** its mistakes cannot be noticed either.

## Consequences

- No value, difference, duration, number of measurements or date reaches the model, so whoever runs the model server learns less about the **User**.
- References, digits and the inserted values are checked exactly. Everything else depends on known words, also numbers in words and the names of values and periods. A wrong statement in an unusual wording could pass if it stood in a sentence with a reference, such as "a perfect `{average}`". Since #51 an answer can only consist of a list of plain words besides the names of values and periods, so what remains is what can be said wrongly with those. Every such case that is found becomes a test.
- Some right answers are rejected because of an unusual wording. The model then needs another call, and sometimes the question ends with an error. We prefer that to a wrong answer.
- The model cannot adapt a value to its sentence, so values are worded to fit after the words it is told to use.
- A new value needs a meaning, a wording in both languages and the words it may be called by.
