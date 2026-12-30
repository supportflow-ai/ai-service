import json

import httpx
import pytest
from fastapi.testclient import TestClient

from supportflow_ai.application.classification.service import ClassifyTicket
from supportflow_ai.config import Settings
from supportflow_ai.main import create_app

TOKEN = "secure-integration-test-service-token-very-long"
SECONDARY_TOKEN = "secure-secondary-service-token-very-long"
PAYLOAD = {
    "requestId": "00000000-0000-0000-0000-000000000001",
    "ticketId": "00000000-0000-0000-0000-000000000002",
    "ticketRevision": 1,
    "inputHash": "a" * 64,
    "title": "VPN issue",
    "description": "Cisco AnyConnect cannot connect",
}


def _client():
    return TestClient(
        create_app(
            Settings(
                environment="test",
                auth_enabled=True,
                service_token=TOKEN,
                classifier_provider="rule",
                max_request_bytes=1024,
            )
        )
    )


def test_accepts_each_environment_service_bearer():
    app = create_app(
        Settings(
            environment="test",
            auth_enabled=True,
            service_token=TOKEN,
            additional_service_token=SECONDARY_TOKEN,
            classifier_provider="rule",
        )
    )
    with TestClient(app) as client:
        for token in (TOKEN, SECONDARY_TOKEN):
            response = client.post(
                "/v1/ticket-classifications",
                json=PAYLOAD,
                headers={"Authorization": "Bearer " + token},
            )
            assert response.status_code == 200


def test_rejects_wrong_service_bearer():
    with _client() as client:
        response = client.post(
            "/v1/ticket-classifications",
            json=PAYLOAD,
            headers={"Authorization": "Bearer wrong"},
        )
    assert response.status_code == 401


def test_rejects_large_content_length_413():
    with _client() as client:
        response = client.post(
            "/v1/ticket-classifications",
            json={**PAYLOAD, "description": "x" * 2000},
            headers={"Authorization": "Bearer " + TOKEN},
        )
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "payload_too_large"


@pytest.mark.asyncio
async def test_rejects_chunked_payload_without_content_length():
    async def stream():
        yield json.dumps({**PAYLOAD, "description": "x" * 2000}).encode("utf-8")

    app = create_app(
        Settings(
            environment="test",
            auth_enabled=True,
            service_token=TOKEN,
            classifier_provider="rule",
            max_request_bytes=1024,
        )
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.post(
            "/v1/ticket-classifications",
            content=stream(),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + TOKEN},
        )
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "payload_too_large"


def test_rejects_invalid_uuid_hash_and_unknown_fields():
    with _client() as client:
        for changed in (
            {"ticketId": "abc"},
            {"inputHash": "NOT_HASH"},
            {"actions": ["resolve"]},
            {"ticketRevision": -1},
            {"ticketRevision": True},
            {"ticketRevision": "1"},
        ):
            response = client.post(
                "/v1/ticket-classifications",
                json={**PAYLOAD, **changed},
                headers={"Authorization": "Bearer " + TOKEN},
            )
            assert response.status_code == 400
            assert response.json()["detail"] == {"code": "invalid_snapshot"}


def test_production_has_no_openapi_endpoint():
    app = create_app(
        Settings(environment="production", classifier_provider="rule", service_token=TOKEN)
    )
    with TestClient(app) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404


def test_noop_readiness_reports_degraded():
    app = create_app(Settings(environment="test", auth_enabled=False, classifier_provider="noop"))
    with TestClient(app) as client:
        assert client.get("/health/live").status_code == 200
        assert client.get("/health/ready").status_code == 503


def test_snake_case_aliases_not_accepted_by_versioned_contract():
    body = PAYLOAD.copy()
    body["request_id"] = body.pop("requestId")
    with _client() as client:
        response = client.post(
            "/v1/ticket-classifications",
            json=body,
            headers={"Authorization": "Bearer " + TOKEN},
        )
    assert response.status_code == 400


def test_invalid_provider_output_has_controlled_response():
    from supportflow_ai.domain.errors import InvalidProviderOutputError

    class BadClassifier:
        async def classify(self, *, title: str, description: str):
            raise InvalidProviderOutputError("do not expose raw provider details")

    app = create_app(Settings(environment="test", auth_enabled=False, classifier_provider="rule"))
    app.state.classify_ticket = ClassifyTicket(BadClassifier())
    with TestClient(app) as client:
        response = client.post("/v1/ticket-classifications", json=PAYLOAD)
    assert response.status_code == 503
    assert response.json() == {"detail": {"code": "invalid_provider_output"}}
    assert "do not expose" not in response.text


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [TOKEN, SECONDARY_TOKEN, "☃"])
async def test_dual_auth_always_checks_both_tokens(value, monkeypatch):
    from types import SimpleNamespace

    from fastapi import HTTPException
    from fastapi.security import HTTPAuthorizationCredentials

    from supportflow_ai.api import auth

    settings = Settings(
        _env_file=None,
        service_token=TOKEN,
        additional_service_token=SECONDARY_TOKEN,
    )
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(settings=settings)),
        state=SimpleNamespace(),
    )
    calls = []
    compare = auth.secrets.compare_digest

    def record(actual, expected):
        calls.append(expected)
        return compare(actual, expected)

    monkeypatch.setattr(auth.secrets, "compare_digest", record)
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=value)
    if value == "☃":
        with pytest.raises(HTTPException) as error:
            await auth.require_service_bearer(request, credentials)
        assert error.value.status_code == 401
    else:
        await auth.require_service_bearer(request, credentials)
    assert calls == [TOKEN.encode("utf-8"), SECONDARY_TOKEN.encode("utf-8")]


def test_staging_has_no_openapi_endpoint():
    app = create_app(
        Settings(environment="staging", classifier_provider="rule", service_token=TOKEN)
    )
    with TestClient(app) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404


@pytest.mark.parametrize(
    ("raw_code", "expected_code"),
    [
        ("classifier_busy", "classifier_busy"),
        ("classifier_timeout", "classifier_timeout"),
        ("embedding_busy", "embedding_busy"),
        ("internal_secret_detail", "provider_unavailable"),
    ],
)
def test_provider_unavailable_preserves_only_safe_public_codes(raw_code, expected_code):
    from supportflow_ai.domain.errors import ProviderUnavailableError

    class BusyClassifier:
        name = "ml"
        ready = True
        model_version = "test"

        async def classify(self, *, title: str, description: str):
            raise ProviderUnavailableError(raw_code)

    app = create_app(Settings(environment="test", auth_enabled=False, classifier_provider="rule"))
    app.state.classify_ticket = ClassifyTicket(BusyClassifier())
    with TestClient(app) as client:
        response = client.post("/v1/ticket-classifications", json=PAYLOAD)
    assert response.status_code == 503
    assert response.json() == {"detail": {"code": expected_code}}

def test_isolated_production_primary_token_is_production_caller():
    app = create_app(
        Settings(
            environment="production",
            auth_enabled=True,
            service_token=TOKEN,
            classifier_provider="rule",
        )
    )
    with TestClient(app) as client:
        accepted = client.post(
            "/v1/ticket-classifications",
            json=PAYLOAD,
            headers={"Authorization": "Bearer " + TOKEN},
        )
        assert accepted.status_code == 200

        forbidden_profile = client.post(
            "/v1/ticket-classifications",
            json=PAYLOAD,
            headers={
                "Authorization": "Bearer " + TOKEN,
                "X-SupportFlow-Classifier": "rule",
            },
        )
    assert forbidden_profile.status_code == 403
    assert forbidden_profile.json()["detail"]["code"] == "classifier_profile_not_allowed"


def test_staging_primary_token_keeps_staging_profile_routing():
    app = create_app(
        Settings(
            environment="staging",
            auth_enabled=True,
            service_token=TOKEN,
            classifier_provider="noop",
            staging_classifier_provider="rule",
        )
    )
    with TestClient(app) as client:
        response = client.post(
            "/v1/ticket-classifications",
            json=PAYLOAD,
            headers={
                "Authorization": "Bearer " + TOKEN,
                "X-SupportFlow-Classifier": "rule",
            },
        )
    assert response.status_code == 200

@pytest.mark.asyncio
async def test_staging_primary_token_remains_staging_caller():
    from types import SimpleNamespace

    from fastapi.security import HTTPAuthorizationCredentials

    from supportflow_ai.api.auth import require_service_bearer

    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                settings=Settings(
                    _env_file=None,
                    environment="staging",
                    auth_enabled=True,
                    service_token=TOKEN,
                    classifier_provider="rule",
                )
            )
        ),
        state=SimpleNamespace(),
    )
    await require_service_bearer(
        request,
        HTTPAuthorizationCredentials(scheme="Bearer", credentials=TOKEN),
    )
    assert request.state.service_caller == "staging"
