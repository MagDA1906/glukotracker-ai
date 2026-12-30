from app.llm.provider import LLMError


class ExplanationError(LLMError):
    """The answer breaks a rule for what may be said about the facts."""

    message = "Language model gave no usable answer"
    stage = "explanation"


class NoChoiceError(LLMError):
    """The model did not say with one tool what to calculate."""

    message = "Language model gave no usable answer"
    stage = "tools"
