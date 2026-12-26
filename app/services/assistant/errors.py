from app.llm.provider import LLMError


class ModelCallsUsedUpError(LLMError):
    """The model kept requesting tools and never answered."""

    message = "Language model gave no usable answer"
    stage = "limits"
