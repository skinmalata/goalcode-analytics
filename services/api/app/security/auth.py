from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import jwt
from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_session
from app.core.errors import ForbiddenError, UnauthorisedError
from app.core.logging import get_logger
from app.models.admin import AuditLog, UserRole

logger = get_logger("security.auth")


@dataclass(frozen=True)
class AuthContext:
    user_id: str | None
    role: str = "anonymous"
    email: str | None = None
    is_service: bool = False

    @property
    def is_admin(self) -> bool:
        return self.role in ("admin", "operator") or self.is_service

    @property
    def is_authenticated(self) -> bool:
        return self.user_id is not None or self.is_service


def verify_jwt(token: str) -> dict[str, Any]:
    """Verify a Supabase-issued JWT server-side (legacy HS256 or JWKS RS256/ES256)."""
    options = {"verify_aud": False}
    errors: list[Exception] = []
    if settings.supabase_jwt_secret:
        try:
            return jwt.decode(token, settings.supabase_jwt_secret, algorithms=["HS256"], options=options)
        except Exception as exc:
            errors.append(exc)
    if settings.supabase_url:
        try:
            jwks_url = f"{settings.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
            jwk_client = jwt.PyJWKClient(jwks_url)
            signing_key = jwk_client.get_signing_key_from_jwt(token)
            return jwt.decode(token, signing_key.key, algorithms=["RS256", "ES256"], options=options)
        except Exception as exc:
            errors.append(exc)
    if errors:
        raise UnauthorisedError("Invalid or expired token") from errors[-1]
    raise UnauthorisedError("Supabase JWT verification is not configured")


async def get_auth_context(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> AuthContext:
    secret = request.headers.get("x-api-secret")
    if secret and settings.api_secret_key and secret == settings.api_secret_key:
        return AuthContext(user_id=None, role="service", is_service=True)

    header = request.headers.get("authorization")
    if not header:
        return AuthContext(user_id=None, role="anonymous")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise UnauthorisedError("Invalid authorization header")
    try:
        claims = verify_jwt(token)
    except UnauthorisedError:
        raise
    except Exception as exc:
        raise UnauthorisedError("Invalid or expired token") from exc

    user_id = claims.get("sub")
    if not user_id:
        raise UnauthorisedError("Token missing subject")
    result = await session.execute(select(UserRole).where(UserRole.user_id == user_id))
    role_row = result.scalar_one_or_none()
    return AuthContext(user_id=user_id, role=role_row.role if role_row else "user", email=claims.get("email"))


def require_authenticated(auth: AuthContext = Depends(get_auth_context)) -> AuthContext:
    if not auth.is_authenticated:
        raise UnauthorisedError()
    return auth


def require_admin(auth: AuthContext = Depends(get_auth_context)) -> AuthContext:
    if not auth.is_admin:
        raise ForbiddenError("Administrator access required")
    return auth


async def record_audit(
    session: AsyncSession,
    *,
    auth: AuthContext,
    action: str,
    resource_type: str | None = None,
    resource_id: str | None = None,
    details: dict[str, Any] | None = None,
    request: Request | None = None,
) -> None:
    session.add(AuditLog(
        user_id=auth.user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        details=details or {},
        ip_address=request.client.host if request and request.client else None,
    ))
    await session.commit()
