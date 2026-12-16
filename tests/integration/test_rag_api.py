from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from supportflow_ai.config import Settings
from supportflow_ai.main import create_app

_TOKEN = "test-only-service-token-not-a-real-secret"


def _client() -> TestClient:
    app = create_app(Settings(environment="test", service_token=_TOKEN, classifier_provider="rule"))
    return TestClient(app)


def test_rag_synthesize_returns_answered_when_evidence_meets_threshold() -> None:
    client = _client()
    response = client.post(
        "/v1/rag:synthesize",
        headers={"Authorization": f"Bearer {_TOKEN}"},
        json={
            "requestId": str(uuid.uuid4()),
            "ticketTitle": "Không kết nối được VPN",
            "ticketDescription": "Báo lỗi timeout khi đăng nhập VPN",
            "retrievedChunks": [
                {
                    "articleId": str(uuid.uuid4()),
                    "title": "Khắc phục lỗi VPN",
                    "section": "Kiểm tra kết nối",
                    "snippet": "Khởi động lại client và kiểm tra chứng chỉ.",
                    "score": 0.82,
                    "version": 2,
                }
            ],
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "Answered"
    assert body["confidence"] == "High"
    assert len(body["citations"]) == 1
    assert "Khắc phục lỗi VPN" in body["answer"]


def test_rag_synthesize_returns_no_evidence_below_threshold() -> None:
    client = _client()
    response = client.post(
        "/v1/rag:synthesize",
        headers={"Authorization": f"Bearer {_TOKEN}"},
        json={
            "requestId": str(uuid.uuid4()),
            "ticketTitle": "Lỗi lạ",
            "ticketDescription": "Không rõ nguyên nhân",
            "retrievedChunks": [
                {
                    "articleId": str(uuid.uuid4()),
                    "title": "Bài không liên quan",
                    "snippet": "Nội dung khác",
                    "score": 0.15,
                }
            ],
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "NoEvidence"
    assert body["answer"] is None
    assert body["citations"] == []


def test_embeddings_query_requires_auth_and_returns_503_when_noop() -> None:
    client = _client()
    payload = {"requestId": str(uuid.uuid4()), "text": "VPN timeout", "profileId": "default"}

    unauth = client.post("/v1/embeddings:query", json=payload)
    assert unauth.status_code == 401

    res = client.post(
        "/v1/embeddings:query",
        headers={"Authorization": f"Bearer {_TOKEN}"},
        json=payload,
    )
    assert res.status_code == 503
    assert res.json()["detail"]["code"] == "embedding_provider_unavailable"


class _FakeEmbedder:
    model_name = "fake-e5"
    ready = True

    def embed_many(self, texts: list[str]) -> list[list[float]]:
        if any(len(t) > 50 for t in texts):
            raise ValueError("embedding_input_too_long")
        return [[0.5, 0.5, 0.5] for _ in texts]


class _FakePreparer:
    def __init__(self) -> None:
        self.embedder = _FakeEmbedder()


def test_embeddings_query_uses_embed_many_and_validates_length() -> None:
    from supportflow_ai.domain.knowledge import PROFILE

    app = create_app(
        Settings(environment="test", service_token=_TOKEN, classifier_provider="rule"),
        index_preparer=_FakePreparer(),  # type: ignore[arg-type]
    )
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {_TOKEN}"}

    ok = client.post(
        "/v1/embeddings:query",
        headers=headers,
        json={"requestId": str(uuid.uuid4()), "text": "VPN timeout", "profileId": PROFILE.id},
    )
    assert ok.status_code == 200
    assert ok.json()["dimensions"] == 3
    assert ok.json()["vector"] == [0.5, 0.5, 0.5]

    wrong_profile = client.post(
        "/v1/embeddings:query",
        headers=headers,
        json={
            "requestId": str(uuid.uuid4()),
            "text": "VPN timeout",
            "profileId": "unknown-profile",
        },
    )
    assert wrong_profile.status_code == 400
    assert wrong_profile.json()["detail"]["code"] == "unsupported_embedding_profile"

    too_long = client.post(
        "/v1/embeddings:query",
        headers=headers,
        json={"requestId": str(uuid.uuid4()), "text": "x" * 60, "profileId": PROFILE.id},
    )
    assert too_long.status_code == 400
    assert too_long.json()["detail"]["code"] == "query_too_long"

    oversized = client.post(
        "/v1/embeddings:query",
        headers=headers,
        content=b"{" + b"a" * 40_000 + b"}",
    )
    assert oversized.status_code == 413
    assert oversized.json()["detail"]["code"] == "payload_too_large"
