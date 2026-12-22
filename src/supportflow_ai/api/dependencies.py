from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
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
    selected_profile = request.headers.get("x-supportflow-classifier")

    if caller == "development":
        return request.app.state.classify_ticket

    if caller == "staging":
        if selected_profile is None:
            return request.app.state.classify_ticket_by_caller["staging"]
        profile = selected_profile.strip().casefold()
        available = request.app.state.classify_ticket_by_profile.get("staging", {})
        if profile not in available:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": "invalid_classifier_profile"},
            )
        return available[profile]

    if selected_profile is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "classifier_profile_not_allowed"},
        )

    classifiers = request.app.state.classify_ticket_by_caller
    return classifiers.get(caller, classifiers["default"])
