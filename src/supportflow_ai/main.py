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


def create_app(
    settings: Settings | None = None, *, index_preparer: PrepareKnowledgeIndex | None = None,
) -> FastAPI:
    settings = settings if settings is not None else get_settings()
    configure_logging(settings.log_level)
    hide_docs = settings.environment in {"staging", "production"}

    has_environment_routing = (
        settings.additional_service_token is not None
        and settings.staging_classifier_provider is not None
    )
    if has_environment_routing:
        staging_settings = settings.model_copy(
            update={"classifier_provider": settings.staging_classifier_provider}
        )
        production_settings = settings.model_copy(
            update={"classifier_provider": settings.production_classifier_provider}
        )
        staging_classifier = build_classifier(staging_settings)
        production_classifier = build_classifier(production_settings)

        # Staging may explicitly select either provider. Reuse an existing Rule
        # instance when Production also uses Rule; never expose this selector to Production.
        if settings.production_classifier_provider == "rule":
            staging_rule_classifier = production_classifier
        elif settings.staging_classifier_provider == "rule":
            staging_rule_classifier = staging_classifier
        else:
            staging_rule_classifier = build_classifier(
                settings.model_copy(update={"classifier_provider": "rule"})
            )
        staging_ml_classifier = (
            staging_classifier
            if settings.staging_classifier_provider == "ml"
            else build_classifier(settings.model_copy(update={"classifier_provider": "ml"}))
        )

        classifier_by_caller = {
            "staging": staging_classifier,
            "production": production_classifier,
            "default": production_classifier,
        }
        classifier_by_profile = {
            "staging": {
                "rule": ClassifyTicket(staging_rule_classifier),
                "ml": ClassifyTicket(staging_ml_classifier),
            }
        }
        classifiers = tuple({
            id(item): item for item in (
                staging_classifier, production_classifier,
                staging_rule_classifier, staging_ml_classifier,
            )
        }.values())
        health_classifier = production_classifier
    else:
        classifier = build_classifier(settings)
        classifier_by_caller = {"default": classifier, "development": classifier}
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
    app.state.prepare_knowledge_index = index_preparer
    app.add_middleware(LimitRequestBodyMiddleware, max_bytes=settings.max_request_bytes)
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(classification_router)
    app.include_router(knowledge_router)
    app.include_router(rag_router)
    return app
