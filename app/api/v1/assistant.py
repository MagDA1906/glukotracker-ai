from uuid import UUID

from fastapi import APIRouter, Depends

from app.api.dependencies import get_assistant_service, get_current_user
from app.api.routes import PrivateInputRoute
from app.models.user import User
from app.schemas.assistant import AskRequest, AskResponse
from app.services.assistant.service import AssistantService

router = APIRouter(
    prefix="/datasets/{dataset_id}",
    tags=["Assistant"],
    dependencies=[Depends(get_current_user)],
    route_class=PrivateInputRoute,
)


@router.post(
    "/ask",
    response_model=AskResponse,
)
async def ask(
    dataset_id: UUID,
    payload: AskRequest,
    user: User = Depends(get_current_user),
    service: AssistantService = Depends(get_assistant_service),
):
    return await service.ask(
        dataset_id=dataset_id,
        user_id=user.id,
        question=payload.question,
        timezone=payload.timezone,
    )
