from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials

from supportflow_ai.api.auth import require_service_bearer
from supportflow_ai.api.dependencies import get_classify_ticket
from supportflow_ai.config import Settings
from supportflow_ai.main import create_app

STAGING_TOKEN = "synthetic-staging-token-at-least-32-characters"
PRODUCTION_TOKEN = "synthetic-production-token-at-least-32-characters"


class FakeClassifier:
    def __init__(self, name: str):
        self.name = name
        self.ready = True


def _request(settings: Settings, headers: list[tuple[bytes, bytes]] | None = None) -> Request:
    app = SimpleNamespace(state=SimpleNamespace(settings=settings))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/v1/ticket-classifications",
        "raw_path": b"/v1/ticket-classifications",
        "query_string": b"",
        "headers": headers or [],
        "server": ("test", 80),
        "client": ("test", 1000),
        "app": app,
    }
    return Request(scope)


@pytest.fixture
def shared_settings() -> Settings:
    return Settings(
        _env_file=None,
        environment="production",
        service_token=STAGING_TOKEN,
        additional_service_token=PRODUCTION_TOKEN,
        staging_classifier_provider="ml",
        production_classifier_provider="rule",
        classifier_model_dir="/opt/ml-model",
        embedding_provider="noop",
    )


@pytest.mark.asyncio
async def test_staging_token_is_identified_without_trusting_headers(shared_settings):
    request = _request(shared_settings)
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=STAGING_TOKEN)

    await require_service_bearer(request, credentials)

    assert request.state.service_caller == "staging"


@pytest.mark.asyncio
async def test_production_token_is_identified_as_production(shared_settings):
    request = _request(shared_settings)
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=PRODUCTION_TOKEN)

    await require_service_bearer(request, credentials)

    assert request.state.service_caller == "production"


@pytest.mark.asyncio
async def test_invalid_token_is_rejected(shared_settings):
    request = _request(shared_settings)
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials="x" * 40)

    with pytest.raises(HTTPException) as error:
        await require_service_bearer(request, credentials)

    assert error.value.status_code == 401
    assert error.value.detail == {"code": "invalid_service_credential"}


def test_shared_runtime_builds_both_profiles_and_production_rule(monkeypatch, shared_settings):
    built = []

    def fake_build(settings):
        classifier = FakeClassifier(settings.classifier_provider)
        built.append(classifier.name)
        return classifier

    monkeypatch.setattr("supportflow_ai.main.build_classifier", fake_build)
    app = create_app(shared_settings)

    assert built == ["ml", "rule"]
    assert len(app.state.classifiers) == 2
    assert app.state.classify_ticket_by_caller["staging"]._classifier.name == "ml"
    assert app.state.classify_ticket_by_caller["production"]._classifier.name == "rule"
    assert app.state.classify_ticket_by_profile["staging"]["rule"]._classifier.name == "rule"
    assert app.state.classify_ticket_by_profile["staging"]["ml"]._classifier.name == "ml"


def test_staging_only_runtime_builds_both_profiles_without_production_token(monkeypatch):
    settings = Settings(
        _env_file=None,
        environment="staging",
        service_token=STAGING_TOKEN,
        staging_classifier_provider="ml",
        classifier_model_dir="/opt/ml-model",
        embedding_provider="local-e5",
        embedding_cache_dir="/opt/models",
    )
    built = []

    def fake_build(provider_settings):
        classifier = FakeClassifier(provider_settings.classifier_provider)
        built.append(classifier.name)
        return classifier

    monkeypatch.setattr("supportflow_ai.main.build_classifier", fake_build)
    monkeypatch.setattr("supportflow_ai.main.build_knowledge_index_preparer", lambda _: object())
    app = create_app(settings)

    assert built == ["ml", "rule"]
    assert app.state.classify_ticket_by_caller["staging"]._classifier.name == "ml"
    assert app.state.classify_ticket_by_profile["staging"]["rule"]._classifier.name == "rule"
    assert app.state.classify_ticket_by_profile["staging"]["ml"]._classifier.name == "ml"
    assert app.state.classifier is app.state.classifiers[0]


def test_staging_can_select_rule_or_ml_using_authenticated_token(shared_settings):
    request = _request(
        shared_settings,
        headers=[(b"x-supportflow-classifier", b"rule")],
    )
    request.app.state.classify_ticket_by_profile = {
        "staging": {
            "rule": SimpleNamespace(name="rule-use-case"),
            "ml": SimpleNamespace(name="ml-use-case"),
        }
    }
    request.app.state.classify_ticket_by_caller = {
        "staging": SimpleNamespace(name="default-ml-use-case"),
        "default": SimpleNamespace(name="default-use-case"),
    }
    request.state.service_caller = "staging"

    assert get_classify_ticket(request).name == "rule-use-case"

    ml_request = _request(
        shared_settings,
        headers=[(b"x-supportflow-classifier", b"ml")],
    )
    ml_request.app.state.classify_ticket_by_profile = request.app.state.classify_ticket_by_profile
    ml_request.app.state.classify_ticket_by_caller = request.app.state.classify_ticket_by_caller
    ml_request.state.service_caller = "staging"
    assert get_classify_ticket(ml_request).name == "ml-use-case"


def test_staging_rejects_unknown_classifier_profile(shared_settings):
    request = _request(
        shared_settings,
        headers=[(b"x-supportflow-classifier", b"remote-llm")],
    )
    request.app.state.classify_ticket_by_profile = {"staging": {"rule": object(), "ml": object()}}
    request.state.service_caller = "staging"

    with pytest.raises(HTTPException) as error:
        get_classify_ticket(request)

    assert error.value.status_code == 400
    assert error.value.detail == {"code": "invalid_classifier_profile"}


def test_production_cannot_override_classifier_profile(shared_settings):
    request = _request(
        shared_settings,
        headers=[(b"x-supportflow-classifier", b"ml")],
    )
    request.app.state.classify_ticket_by_caller = {
        "production": SimpleNamespace(name="production-rule"),
        "default": SimpleNamespace(name="default-rule"),
    }
    request.state.service_caller = "production"

    with pytest.raises(HTTPException) as error:
        get_classify_ticket(request)

    assert error.value.status_code == 403
    assert error.value.detail == {"code": "classifier_profile_not_allowed"}


@pytest.mark.asyncio
async def test_classifier_dependency_uses_authenticated_caller(shared_settings):
    request = _request(shared_settings)
    request.app.state.classify_ticket_by_caller = {
        "staging": SimpleNamespace(name="staging-use-case"),
        "production": SimpleNamespace(name="production-use-case"),
        "default": SimpleNamespace(name="default-use-case"),
    }

    request.state.service_caller = "staging"
    assert get_classify_ticket(request).name == "staging-use-case"

    request.state.service_caller = "production"
    assert get_classify_ticket(request).name == "production-use-case"
