from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.providers.base import ProviderError


class AppError(Exception):
    def __init__(self, status_code: int, detail: str, code: str = "app_error"):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.code = code


class NotFoundError(AppError):
    def __init__(self, detail: str = "Resource not found"):
        super().__init__(404, detail, "not_found")


class UnauthorisedError(AppError):
    def __init__(self, detail: str = "Authentication required"):
        super().__init__(401, detail, "unauthorised")


class ForbiddenError(AppError):
    def __init__(self, detail: str = "Insufficient permissions"):
        super().__init__(403, detail, "forbidden")


class ConflictError(AppError):
    def __init__(self, detail: str = "Resource conflict"):
        super().__init__(409, detail, "conflict")


async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"error": {"code": exc.code, "message": exc.detail}})


async def http_error_handler(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"error": {"code": "http_error", "message": str(exc.detail)}})


async def provider_error_handler(_request: Request, exc: ProviderError) -> JSONResponse:
    return JSONResponse(status_code=502, content={"error": {"code": "provider_error", "message": str(exc)}})


async def unhandled_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=500, content={"error": {"code": "internal_error", "message": "An unexpected error occurred"}})
