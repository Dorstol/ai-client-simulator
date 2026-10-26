from __future__ import annotations

from fastapi import APIRouter, Depends

from src.modules.profiles.dependencies import get_profile_service
from src.modules.profiles.exceptions import ProfileNotFound
from src.modules.profiles.schemas import ProfileResponse, ProfileUpdate
from src.modules.profiles.service import ProfileService
from src.modules.users.dependencies import require_user
from src.modules.users.models import User

router = APIRouter(prefix="/profile", tags=["profile"])


@router.get("", response_model=ProfileResponse)
async def get_profile(
    user: User = Depends(require_user),
    service: ProfileService = Depends(get_profile_service),
) -> ProfileResponse:
    profile = await service.get(user.id)
    if profile is None:
        raise ProfileNotFound()
    return ProfileResponse.model_validate(profile)


@router.put("", response_model=ProfileResponse)
async def put_profile(
    body: ProfileUpdate,
    user: User = Depends(require_user),
    service: ProfileService = Depends(get_profile_service),
) -> ProfileResponse:
    return ProfileResponse.model_validate(await service.upsert(user.id, body))
