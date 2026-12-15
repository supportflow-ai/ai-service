FROM python:3.12-slim AS builder

ENV PIP_NO_CACHE_DIR=1
WORKDIR /build
COPY pyproject.toml README.md requirements-runtime.lock ./
COPY src ./src
RUN python -m pip wheel --wheel-dir /wheels -r requirements-runtime.lock \
    && python -m pip wheel --no-deps --wheel-dir /wheels .

FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN groupadd --system app && useradd --system --gid app --create-home app
WORKDIR /app
COPY --from=builder /wheels /wheels
COPY requirements-runtime.lock ./
RUN python -m pip install --no-index --find-links=/wheels -r requirements-runtime.lock \
    && python -m pip install --no-index --no-deps --find-links=/wheels supportflow-ai-service \
    && rm -rf /wheels

USER app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=2)" || exit 1
CMD ["uvicorn", "supportflow_ai.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]

# Đặt trước embeddings: Docker lấy stage cuối làm target mặc định.
# shortcut: artifact được copy từ ngữ cảnh build chứ chưa tải từ kho có ghim hash; nâng khi chốt nơi lưu artifact.
FROM runtime AS ml
ARG ML_ARTIFACT_DIR=ml-artifact
USER root
COPY requirements-ml.txt ./
RUN python -m pip install -r requirements-ml.txt
COPY ${ML_ARTIFACT_DIR} /opt/ml-model
RUN chmod -R a+rX /opt/ml-model \
    && python -c "from supportflow_ai.adapters.classifiers.ml.artifact import load_manifest, load_verified_bytes as v; m = load_manifest('/opt/ml-model'); [v(m, f) for f in m.files]"
ENV SUPPORTFLOW_AI_CLASSIFIER_PROVIDER=ml \
    SUPPORTFLOW_AI_CLASSIFIER_MODEL_DIR=/opt/ml-model
USER app

FROM ml AS embeddings
USER root
COPY requirements-embeddings.txt /opt/requirements-embeddings.txt
RUN python -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.9.0 \
    && python -m pip install -r /opt/requirements-embeddings.txt
COPY scripts/download_embedding_model.py /opt/download_embedding_model.py
RUN python /opt/download_embedding_model.py --cache-dir /opt/models \
    && chmod -R a+rX /opt/models
ENV SUPPORTFLOW_AI_CLASSIFIER_PROVIDER=noop \
    SUPPORTFLOW_AI_CLASSIFIER_MODEL_DIR=/opt/ml-model \
    SUPPORTFLOW_AI_EMBEDDING_CACHE_DIR=/opt/models \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1
USER app
HEALTHCHECK --interval=15s --timeout=3s --start-period=120s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=2); urllib.request.urlopen('http://127.0.0.1:8000/health/embedding', timeout=2)" || exit 1
