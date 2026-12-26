from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute


class PrivateInputRoute(APIRoute):
    """Leave the rejected input out of validation errors.

    FastAPI repeats it in the 422 response. Use this route where the input can
    contain a password or health data.
    """

    def get_route_handler(
        self,
    ) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def handle_without_input(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError as error:
                raise RequestValidationError(
                    [
                        {key: value for key, value in item.items() if key != "input"}
                        for item in error.errors()
                    ]
                ) from None

        return handle_without_input
