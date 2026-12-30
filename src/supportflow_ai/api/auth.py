from __future__ import annotations

import secrets

from fastapi import HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer_scheme = HTTPBearer(auto_error=False)


async def require_service_bearer(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = None,
) -> None:
    settings = request.app.state.settings
    if not settings.auth_enabled:
        request.state.service_caller = "development"
        return
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_service_credential"},
            headers={"WWW-Authenticate": "Bearer"},
        )

    valid_scheme = credentials.scheme.casefold() == "bearer"
    supplied = credentials.credentials.encode("utf-8")
    staging = (
        settings.service_token.get_secret_value().encode("utf-8")
        if settings.service_token
        else b""
    )
    production = (
        settings.additional_service_token.get_secret_value().encode("utf-8")
        if settings.additional_service_token
        else b""
    )
    is_staging = secrets.compare_digest(supplied, staging)
    is_production = secrets.compare_digest(supplied, production) if production else False
    if not valid_scheme or not (is_staging or is_production):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_service_credential"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    if settings.environment == "production" and settings.additional_service_token is None:
        # An isolated Production runtime has one primary token, which identifies
        # its caller as Production rather than Staging.
        request.state.service_caller = "production"
    else:
        request.state.service_caller = "staging" if is_staging else "production"
