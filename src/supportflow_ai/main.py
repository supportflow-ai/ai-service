from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from supportflow_ai.api.errors import register_exception_handlers
from supportflow_ai.api.middleware import LimitRequestBodyMiddleware
from supportflow_ai.api.routes.classification import router as classification_router
from supportflow_ai.api.routes.health import router as health_router
from supportflow_ai.api.routes.knowledge import router as knowledge_router
from supportflow_ai.api.routes.rag import router as rag_router
from supportflow_ai.application.classification.service import ClassifyTicket
from supportflow_ai.application.embedding.index import PrepareKnowledgeIndex
from supportflow_ai.bootstrap import build_classifier, build_knowledge_index_preparer
from supportflow_ai.config import Settings, get_settings
from supportflow_ai.observability.logging import configure_logging


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield
    seen: set[int] = set()
    for classifier in app.state.classifiers:
        if id(classifier) in seen:
            continue
        seen.add(id(classifier))
        close = getattr(classifier, "close", None)
        if close is not None:
            close()


def _staging_classifier_profiles(settings: Settings):
    staging_settings = settings.model_copy(
        update={"classifier_provider": settings.staging_classifier_provider}
    )
    staging_classifier = build_classifier(staging_settings)
    rule_classifier = (
        staging_classifier
        if settings.staging_classifier_provider == "rule"
        else build_classifier(settings.model_copy(update={"classifier_provider": "rule"}))
    )
    ml_classifier = (
        staging_classifier
        if settings.staging_classifier_provider == "ml"
        else build_classifier(settings.model_copy(update={"classifier_provider": "ml"}))
    )
    profiles = {
        "rule": ClassifyTicket(rule_classifier),
        "ml": ClassifyTicket(ml_classifier),
    }
    unique_classifiers = tuple({
        id(item): item for item in (staging_classifier, rule_classifier, ml_classifier)
    }.values())
    return staging_classifier, rule_classifier, profiles, unique_classifiers


def create_app(
    settings: Settings | None = None, *, index_preparer: PrepareKnowledgeIndex | None = None,
) -> FastAPI:
    settings = settings if settings is not None else get_settings()
    configure_logging(settings.log_level)
    hide_docs = settings.environment in {"staging", "production"}

    has_shared_environment_routing = (
        settings.additional_service_token is not None
        and settings.staging_classifier_provider is not None
    )
    has_staging_only_profiles = (
        settings.environment == "staging"
        and settings.additional_service_token is None
        and settings.staging_classifier_provider is not None
    )

    if has_shared_environment_routing:
        staging_classifier, staging_rule, staging_profiles, staging_instances = (
            _staging_classifier_profiles(settings)
        )
        if settings.production_classifier_provider == "rule":
            production_classifier = staging_rule
        elif settings.production_classifier_provider == settings.staging_classifier_provider:
            production_classifier = staging_classifier
        else:
            production_settings = settings.model_copy(
                update={"classifier_provider": settings.production_classifier_provider}
            )
            production_classifier = build_classifier(production_settings)

        classifier_by_caller = {
            "staging": staging_classifier,
            "production": production_classifier,
            "default": production_classifier,
        }
        classifier_by_profile = {"staging": staging_profiles}
        classifiers = tuple({
            id(item): item for item in (*staging_instances, production_classifier)
        }.values())
        health_classifier = production_classifier
    elif has_staging_only_profiles:
        staging_classifier, _, staging_profiles, classifiers = (
            _staging_classifier_profiles(settings)
        )
        classifier_by_caller = {
            "staging": staging_classifier,
            "default": staging_classifier,
        }
        classifier_by_profile = {"staging": staging_profiles}
        health_classifier = staging_classifier
    else:
        classifier = build_classifier(settings)
        classifier_by_caller = {
            "staging": classifier,
            "production": classifier,
            "default": classifier,
            "development": classifier,
        }
        classifier_by_profile = {}
        classifiers = (classifier,)
        health_classifier = classifier

    app = FastAPI(title="SupportFlow AI Service", version="0.1.1",
                  docs_url=None if hide_docs else "/docs",
                  openapi_url=None if hide_docs else "/openapi.json",
                  redoc_url=None, lifespan=_lifespan)
    app.state.settings = settings
    app.state.classifiers = classifiers
    app.state.classifier = health_classifier
    app.state.classify_ticket_by_caller = {
        caller: ClassifyTicket(provider) for caller, provider in classifier_by_caller.items()
    }
    app.state.classify_ticket_by_profile = classifier_by_profile
    app.state.classify_ticket = app.state.classify_ticket_by_caller["default"]
    if index_preparer is None:
        index_preparer = build_knowledge_index_preparer(settings)
    shared_embedder = getattr(index_preparer, "embedder", None)
    if shared_embedder is not None:
        for classifier in classifiers:
            attach = getattr(classifier, "attach_embedder", None)
            if callable(attach):
                attach(shared_embedder)
    app.state.prepare_knowledge_index = index_preparer
    app.add_middleware(LimitRequestBodyMiddleware, max_bytes=settings.max_request_bytes)
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(classification_router)
    app.include_router(knowledge_router)
    app.include_router(rag_router)
    return app
