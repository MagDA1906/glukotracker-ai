from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from app.services.errors import DatasetNotFoundError


async def _dataset_not_found(request: Request, error: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={"detail": str(error)},
    )


def add_error_handlers(app: FastAPI) -> None:
    """Map domain errors that mean the same for every endpoint to HTTP responses."""
    app.add_exception_handler(DatasetNotFoundError, _dataset_not_found)
