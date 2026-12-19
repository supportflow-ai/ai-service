import pytest
from pydantic import ValidationError

from supportflow_ai.config import Settings


def test_auth_enabled_by_default_and_no_default_token():
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_staging_cannot_disable_auth():
    with pytest.raises(ValidationError):
        Settings(environment="staging", auth_enabled=False)


def test_production_cannot_disable_auth():
    with pytest.raises(ValidationError):
        Settings(environment="production", auth_enabled=False)


def test_placeholder_token_rejected():
    with pytest.raises(ValidationError):
        Settings(service_token="replace-with-a-long-random-service-token")


def test_duplicate_service_tokens_rejected():
    token = "synthetic-test-service-token-at-least-32-characters"
    with pytest.raises(ValidationError):
        Settings(service_token=token, additional_service_token=token)


def test_invalid_request_budget_rejected():
    with pytest.raises(ValidationError):
        Settings(auth_enabled=False, max_request_bytes=99)


def test_compose_prefixed_settings_enable_authenticated_rule_provider(monkeypatch):
    monkeypatch.setenv("SUPPORTFLOW_AI_ENVIRONMENT", "production")
    monkeypatch.setenv(
        "SUPPORTFLOW_AI_SERVICE_TOKEN", "synthetic-test-service-token-at-least-32-characters"
    )
    monkeypatch.setenv(
        "SUPPORTFLOW_AI_ADDITIONAL_SERVICE_TOKEN",
        "synthetic-production-service-token-at-least-32-characters",
    )
    monkeypatch.setenv("SUPPORTFLOW_AI_CLASSIFIER_PROVIDER", "rule")
    monkeypatch.setenv("SUPPORTFLOW_AI_AUTH_ENABLED", "true")
    settings = Settings(_env_file=None)
    assert settings.environment == "production"
    assert settings.auth_enabled
    assert settings.classifier_provider == "rule"
    assert len(settings.accepted_service_tokens) == 2


@pytest.mark.parametrize(
    "second", ["", "short", "b" * 32 + " ", "a" * 32, "replace-with-a-long-random-service-token"]
)
def test_invalid_second_token_does_not_leak_primary(second):
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, service_token="a" * 32, additional_service_token=second)
    assert "a" * 32 not in str(error.value)


@pytest.mark.parametrize("auth_enabled", [False, True])
def test_additional_cannot_replace_primary_token(auth_enabled):
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            service_token=None,
            auth_enabled=auth_enabled,
            additional_service_token="b" * 32,
        )
