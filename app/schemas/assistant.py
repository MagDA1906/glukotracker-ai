from typing import Annotated, Any
from zoneinfo import ZoneInfo

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints


def _require_valid_unicode(question: str) -> str:
    try:
        question.encode()
    except UnicodeEncodeError:
        raise ValueError("Question must be valid Unicode text") from None

    return question


# The model receives UTF-8, which an unpaired surrogate does not have.
Question = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=1000),
    AfterValidator(_require_valid_unicode),
]


class AskRequest(BaseModel):
    question: Question
    timezone: ZoneInfo = ZoneInfo("UTC")


class ToolCallResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    arguments: dict[str, Any]
    result: dict[str, Any]


class AskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    answer: str
    tool_calls: list[ToolCallResponse]
