from app.llm.provider import LLMError


class ModelCallsUsedUpError(LLMError):
    """The model kept requesting tools and never answered."""

    message = "Language model gave no usable answer"
    stage = "limits"


class OwnNumbersError(LLMError):
    """The answer has numbers that the backend did not give to the model."""

    message = "Language model gave no usable answer"
    stage = "numbers"


class NoResultError(LLMError):
    """The model answered without having run a tool."""

    message = "Language model gave no usable answer"
    stage = "tools"
