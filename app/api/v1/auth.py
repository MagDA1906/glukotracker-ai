from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from app.api.dependencies import get_auth_service
from app.schemas.auth import (
    AccessTokenResponse,
    LoginRequest,
    RegisterRequest,
    UserResponse,
)
from app.services.auth import AuthService
from app.services.errors import EmailAlreadyRegisteredError, InvalidCredentialsError
from app.services.tokens import ACCESS_TOKEN_LIFETIME


class CredentialsRoute(APIRoute):
    """Leave the rejected input out of validation errors.

    FastAPI repeats it in the 422 response, and here it can contain a password.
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


router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
    route_class=CredentialsRoute,
)


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register(
    payload: RegisterRequest,
    service: AuthService = Depends(get_auth_service),
):
    try:
        return await service.register(
            payload.email, payload.password.get_secret_value()
        )
    except EmailAlreadyRegisteredError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error


@router.post(
    "/login",
    response_model=AccessTokenResponse,
)
async def login(
    payload: LoginRequest,
    service: AuthService = Depends(get_auth_service),
):
    try:
        access_token = await service.login(
            payload.email, payload.password.get_secret_value()
        )
    except InvalidCredentialsError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(error),
        ) from error

    return AccessTokenResponse(
        access_token=access_token,
        expires_in=int(ACCESS_TOKEN_LIFETIME.total_seconds()),
    )
