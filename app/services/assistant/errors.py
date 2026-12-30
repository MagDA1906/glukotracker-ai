from app.llm.provider import LLMError


class ModelCallsUsedUpError(LLMError):
    """The model kept requesting tools and never answered."""

    message = "Language model gave no usable answer"
    stage = "limits"


class ExplanationError(LLMError):
    """The answer breaks a rule for what may be said about the facts."""

    message = "Language model gave no usable answer"
    stage = "explanation"


class NoResultError(LLMError):
    """The model answered without having run a tool."""

    message = "Language model gave no usable answer"
    stage = "tools"
