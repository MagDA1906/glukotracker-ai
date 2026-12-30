from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from app.llm.provider import (
    LLMResponseError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from app.services.assistant.errors import (
    ExplanationError,
    ModelCallsUsedUpError,
    NoResultError,
)
from app.services.errors import DatasetNotFoundError

# Domain errors that mean the same for every endpoint.
STATUS_CODES: dict[type[Exception], int] = {
    DatasetNotFoundError: status.HTTP_404_NOT_FOUND,
    LLMResponseError: status.HTTP_502_BAD_GATEWAY,
    ModelCallsUsedUpError: status.HTTP_502_BAD_GATEWAY,
    NoResultError: status.HTTP_502_BAD_GATEWAY,
    ExplanationError: status.HTTP_502_BAD_GATEWAY,
    LLMUnavailableError: status.HTTP_503_SERVICE_UNAVAILABLE,
    LLMTimeoutError: status.HTTP_504_GATEWAY_TIMEOUT,
}


async def _respond(request: Request, error: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=STATUS_CODES[type(error)],
        content={"detail": str(error)},
    )


def add_error_handlers(app: FastAPI) -> None:
    """Map domain errors that mean the same for every endpoint to HTTP responses."""
    for error in STATUS_CODES:
        app.add_exception_handler(error, _respond)
