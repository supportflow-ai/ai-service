from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse

router = APIRouter(tags=["health"])


@router.get("/health/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready")
async def ready(request: Request):
    classifiers = request.app.state.classifiers
    if len(classifiers) == 1:
        classifiers = (request.app.state.classifier,)
    not_ready = [classifier.name for classifier in classifiers if not classifier.ready]
    if not_ready:
        if len(classifiers) == 1:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={"status": "degraded", "classifier": classifiers[0].name},
            )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "degraded", "classifiers_not_ready": not_ready},
        )
    if len(classifiers) == 1:
        return {"status": "ready", "classifier": classifiers[0].name}
    return {"status": "ready", "classifiers": sorted({c.name for c in classifiers})}


@router.get("/health/embedding")
async def embedding_ready(request: Request):
    preparer = request.app.state.prepare_knowledge_index
    available = preparer is not None and preparer.ready
    return JSONResponse(
        status_code=200 if available else 503,
        content={"status": "ready" if available else "degraded"},
    )
