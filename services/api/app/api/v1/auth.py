from __future__ import annotations

from fastapi import APIRouter, Depends
from app.schemas.common import ORMModel
from app.security.auth import AuthContext, get_auth_context

router = APIRouter(prefix="/auth", tags=["auth"])


class AuthMeOut(ORMModel):
    user_id: str | None
    role: str
    is_admin: bool
    is_authenticated: bool
    email: str | None = None


@router.get("/me", response_model=AuthMeOut)
async def auth_me(auth: AuthContext = Depends(get_auth_context)) -> AuthMeOut:
    return AuthMeOut(user_id=auth.user_id, role=auth.role, is_admin=auth.is_admin,
                     is_authenticated=auth.is_authenticated, email=auth.email)
