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
        return

    if credentials is None:
        # FastAPI does not inject security dependencies into plain functions automatically;
        # the route dependency wrapper in dependencies.py supplies this value.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_service_credential"},
            headers={"WWW-Authenticate": "Bearer"},
        )

    valid_scheme = credentials.scheme.casefold() == "bearer"
    supplied = credentials.credentials.encode("utf-8")
    valid_token = False
    for token in settings.accepted_service_tokens:
        # Evaluate every configured token as UTF-8 bytes to avoid non-ASCII TypeError
        # and avoid revealing which environment token matched.
        valid_token |= secrets.compare_digest(
            supplied,
            token.get_secret_value().encode("utf-8"),
        )
    if not valid_scheme or not valid_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_service_credential"},
            headers={"WWW-Authenticate": "Bearer"},
        )
