from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials

from supportflow_ai.api.auth import bearer_scheme, require_service_bearer
from supportflow_ai.application.classification.service import ClassifyTicket


async def authorize_service(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> None:
    await require_service_bearer(request, credentials)


def get_classify_ticket(request: Request) -> ClassifyTicket:
    caller = getattr(request.state, "service_caller", "development")
    if caller == "development":
        return request.app.state.classify_ticket
    classifiers = request.app.state.classify_ticket_by_caller
    return classifiers.get(caller, classifiers["default"])
