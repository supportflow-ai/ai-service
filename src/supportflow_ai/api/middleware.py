from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from starlette.responses import JSONResponse


class LimitRequestBodyMiddleware:
    """Bound the classification request body before FastAPI parses JSON.

    Buffers at most max_bytes and also handles chunked bodies that omit Content-Length.
    A full request snapshot is needed for classification, so streaming downstream is not required.
    """

    def __init__(self, app: Callable[..., Awaitable[None]], max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: dict[str, Any], receive: Callable, send: Callable) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        route_limits = {
            "/v1/ticket-classifications": self.max_bytes,
            "/v1/knowledge-indexes:prepare": 1_048_576,
            "/v1/rag:synthesize": 262_144,
            "/v1/embeddings:query": 32_768,
        }
        max_bytes = route_limits.get(scope.get("path", ""), self.max_bytes)

        async def reject() -> None:
            response = JSONResponse(
                status_code=413, content={"detail": {"code": "payload_too_large"}}
            )
            await response(scope, receive, send)

        for name, value in scope.get("headers", []):
            if name.lower() == b"content-length":
                try:
                    if int(value) > max_bytes:
                        await reject()
                        return
                except ValueError:
                    pass  # The ASGI server handles malformed HTTP framing.

        content = bytearray()
        while True:
            event = await receive()
            if event["type"] == "http.disconnect":
                return
            if event["type"] != "http.request":
                continue
            part = event.get("body", b"")
            if len(content) + len(part) > max_bytes:
                await reject()
                return
            content.extend(part)
            if not event.get("more_body", False):
                break

        was_replayed = False

        async def replay_receive() -> dict[str, Any]:
            nonlocal was_replayed
            if not was_replayed:
                was_replayed = True
                return {"type": "http.request", "body": bytes(content), "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)
