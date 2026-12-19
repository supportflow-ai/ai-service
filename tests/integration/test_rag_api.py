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


def test_rag_synthesize_accepts_int_score_aligns_medium_band_and_enforces_strict_version() -> None:
    client = _client()
    headers = {"Authorization": f"Bearer {_TOKEN}"}
    base_chunk = {
        "articleId": str(uuid.uuid4()),
        "title": "Hướng dẫn VPN",
        "snippet": "Kiểm tra kết nối và khởi động lại client.",
    }

    int_score = client.post(
        "/v1/rag:synthesize",
        headers=headers,
        json={
            "requestId": str(uuid.uuid4()),
            "ticketTitle": "Lỗi VPN",
            "ticketDescription": "Không vào được mạng nội bộ",
            "retrievedChunks": [{**base_chunk, "score": 1, "version": 1}],
        },
    )
    assert int_score.status_code == 200
    assert int_score.json()["confidence"] == "High"
    assert int_score.json()["score"] == 1.0

    medium_band = client.post(
        "/v1/rag:synthesize",
        headers=headers,
        json={
            "requestId": str(uuid.uuid4()),
            "ticketTitle": "Lỗi VPN",
            "ticketDescription": "Không vào được mạng nội bộ",
            "retrievedChunks": [{**base_chunk, "score": 0.45}],
        },
    )
    assert medium_band.status_code == 200
    assert medium_band.json()["confidence"] == "Medium"

    for invalid_chunk in (
        {**base_chunk, "score": True},
        {**base_chunk, "score": 0.8, "version": True},
        {**base_chunk, "score": 0.8, "version": "2"},
    ):
        rejected = client.post(
            "/v1/rag:synthesize",
            headers=headers,
            json={
                "requestId": str(uuid.uuid4()),
                "ticketTitle": "Lỗi VPN",
                "ticketDescription": "Không vào được mạng nội bộ",
                "retrievedChunks": [invalid_chunk],
            },
        )
        assert rejected.status_code == 400


def test_embeddings_query_checks_embedder_ready_and_finite_vector() -> None:
    from supportflow_ai.domain.knowledge import PROFILE

    class _NotReadyEmbedder:
        model_name = "fake-e5"
        ready = False

        def embed_many(self, texts: list[str]) -> list[list[float]]:
            raise AssertionError("should not be called when not ready")

    class _NanEmbedder:
        model_name = "fake-e5"
        ready = True

        def embed_many(self, texts: list[str]) -> list[list[float]]:
            return [[float("nan"), 0.5]]

    class _Wrap:
        def __init__(self, embedder: object) -> None:
            self.embedder = embedder

    headers = {"Authorization": f"Bearer {_TOKEN}"}
    payload = {"requestId": str(uuid.uuid4()), "text": "VPN timeout", "profileId": PROFILE.id}

    app_not_ready = create_app(
        Settings(environment="test", service_token=_TOKEN, classifier_provider="rule"),
        index_preparer=_Wrap(_NotReadyEmbedder()),  # type: ignore[arg-type]
    )
    res_not_ready = TestClient(app_not_ready).post(
        "/v1/embeddings:query", headers=headers, json=payload,
    )
    assert res_not_ready.status_code == 503
    assert res_not_ready.json()["detail"]["code"] == "embedding_provider_unavailable"

    app_nan = create_app(
        Settings(environment="test", service_token=_TOKEN, classifier_provider="rule"),
        index_preparer=_Wrap(_NanEmbedder()),  # type: ignore[arg-type]
    )
    res_nan = TestClient(app_nan).post("/v1/embeddings:query", headers=headers, json=payload)
    assert res_nan.status_code == 503
    assert res_nan.json()["detail"]["code"] == "invalid_provider_output"
