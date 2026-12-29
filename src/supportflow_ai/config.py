from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from supportflow_ai.adapters.classifiers.ml.inference import (
    MAX_CONCURRENCY_LIMIT,
    MAX_QUEUE_LIMIT,
    MAX_QUEUE_TIMEOUT_S,
)

_UNSAFE_TOKENS = {"replace-with-a-long-random-service-token", "changeme", "your-token"}
ClassifierProvider = Literal["noop", "rule", "ml"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SUPPORTFLOW_AI_", env_file=".env",
                                      extra="ignore", hide_input_in_errors=True)
    environment: Literal["development", "test", "staging", "production"] = "development"
    auth_enabled: bool = True
    service_token: SecretStr | None = None
    additional_service_token: SecretStr | None = None
    classifier_provider: ClassifierProvider = "noop"
    staging_classifier_provider: ClassifierProvider | None = None
    production_classifier_provider: ClassifierProvider | None = None
    classifier_model_dir: str | None = None
    classifier_max_concurrency: int = 2
    classifier_max_queue: int = 16
    classifier_queue_timeout_s: float = 3.0
    allow_dev_stub: bool = False
    embedding_provider: Literal["noop", "local-e5"] = "noop"
    embedding_cache_dir: str | None = None
    log_level: str = "INFO"
    max_request_bytes: int = 65_536

    @property
    def accepted_service_tokens(self) -> tuple[SecretStr, ...]:
        return tuple(
            token
            for token in (self.service_token, self.additional_service_token)
            if token is not None
        )

    @model_validator(mode="after")
    def validate_security(self) -> Settings:
        if self.environment not in {"development", "test"} and not self.auth_enabled:
            raise ValueError("Authentication may only be disabled in development or test.")
        if not 1024 <= self.max_request_bytes <= 1_048_576:
            raise ValueError("max_request_bytes must be in [1024, 1048576].")
        self._validate_classifier()
        if self.additional_service_token is not None:
            if not self.auth_enabled:
                raise ValueError("Additional service token requires authentication.")
            providers_configured = (
                self.staging_classifier_provider is not None
                and self.production_classifier_provider is not None
            )
            providers_missing = (
                self.staging_classifier_provider is None
                and self.production_classifier_provider is None
            )
            if not (providers_configured or providers_missing):
                raise ValueError(
                    "Staging and Production classifier providers must be configured together."
                )
        if self.auth_enabled:
            if self.service_token is None:
                raise ValueError("A primary service token is required when auth is enabled.")
            tokens = [
                token.get_secret_value()
                for token in (self.service_token, self.additional_service_token)
                if token is not None
            ]
            for token in tokens:
                if (
                    token != token.strip()
                    or len(token.strip()) < 32
                    or token.casefold() in _UNSAFE_TOKENS
                ):
                    raise ValueError(
                        "Provide non-placeholder service tokens at least 32 characters long."
                    )
            if len(tokens) != len(set(tokens)):
                raise ValueError("Service tokens must be unique.")
        return self

    def _validate_classifier(self) -> None:
        providers = (
            self.classifier_provider,
            self.staging_classifier_provider,
            self.production_classifier_provider,
        )
        if "ml" in providers and not self.classifier_model_dir:
            raise ValueError("classifier_model_dir is required when any classifier provider is ml.")
        if not 1 <= self.classifier_max_concurrency <= MAX_CONCURRENCY_LIMIT:
            raise ValueError(f"classifier_max_concurrency must be in [1, {MAX_CONCURRENCY_LIMIT}].")
        if not 0 <= self.classifier_max_queue <= MAX_QUEUE_LIMIT:
            raise ValueError(f"classifier_max_queue must be in [0, {MAX_QUEUE_LIMIT}].")
        if not 0.0 < self.classifier_queue_timeout_s <= MAX_QUEUE_TIMEOUT_S:
            raise ValueError(f"classifier_queue_timeout_s must be in (0, {MAX_QUEUE_TIMEOUT_S}].")
        if self.allow_dev_stub and self.environment not in {"development", "test"}:
            raise ValueError("allow_dev_stub may only be enabled in development or test.")


@lru_cache
def get_settings() -> Settings:
    return Settings()
