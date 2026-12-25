"""Huấn luyện ứng viên Hybrid E3b-Cal (TF-IDF + multilingual-e5-small + Temperature Scaling).

Tái sử dụng encoder cục bộ `intfloat/multilingual-e5-small` (revision ghim trong `domain/knowledge`)
đã có sẵn cho luồng Knowledge/RAG. Mọi bước chọn siêu tham số, prefix, trọng số trộn, nhiệt độ
hiệu chuẩn và ngưỡng `tau` đều chỉ dùng `train` + `validation` (OOF theo `GroupKFold`), không đụng
tới `test` và `challenge`.

Chạy từ gốc repo (cần môi trường có cả `requirements-ml.txt` và `requirements-embeddings.txt`):
    python -m training.classifier.train_hybrid \
        --dataset data/trainer/v1_batch3 \
        --out outputs/ml-hybrid-v1.2.0 \
        --embedding-cache-dir <thư mục cache local-e5> \
        --status candidate --artifact-version v1.2.0 \
        --cost-wrong 3.0 --cost-triage 1.0
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
from collections.abc import Sequence
from importlib.metadata import version
from pathlib import Path
from typing import Any

import numpy as np
from scipy.optimize import minimize_scalar
from sklearn.calibration import CalibratedClassifierCV
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score
from sklearn.svm import LinearSVC

from evaluation.metrics import calibration_report
from supportflow_ai.adapters.classifiers.ml.artifact import (
    HYBRID_BLEND_METHODS,
    MANIFEST_NAME,
    SCHEMA_VERSION,
)
from supportflow_ai.adapters.classifiers.ml.contract_pin import CONTRACT_SHA256
from supportflow_ai.adapters.classifiers.ml.provider import MODEL_FILE
from supportflow_ai.adapters.classifiers.ml.text import (
    MODEL_INPUT_MAX_CHARS,
    PREPROCESSING_VERSION,
    compose_input,
)
from supportflow_ai.domain.knowledge import PROFILE
from training.classifier.train import (
    _GIT_SHA,
    _IDENTIFIER,
    CALIBRATION_METHOD,
    DEFAULT_SEED,
    DEV_STUB_THRESHOLD,
    FOLDS_FILE,
    REPO_ROOT,
    SEALED,
    STATUSES,
    TrainingError,
    _calibrate,
    _check_coverage,
    _check_governance,
    _check_rows,
    _choose_threshold,
    _costs,
    _dump,
    _folds_json,
    _git_state,
    _groups,
    _labels,
    _load_rows,
    _out_of_fold,
    _read_dataset_manifest,
    _select,
    _split_sha256,
)

E5_HEAD_FILE = "e5_head.joblib"
_E5_PREFIXES = ("query: ", "passage: ")
_E5_GRID = tuple(
    (estimator, c, weight)
    for estimator in ("logreg", "linearsvc")
    for c in (0.5, 2.0, 8.0, 20.0)
    for weight in (None, "balanced")
)
_BLEND_WEIGHTS = (0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8)


def train_hybrid_classifier(
    dataset_dir: Path,
    out_dir: Path,
    *,
    source_sha: str,
    embedding_cache_dir: Path | None = None,
    embedder: Any = None,
    seed: int = DEFAULT_SEED,
    status: str = "dev-stub",
    name: str = "tfidf-e5-hybrid",
    artifact_version: str = "dev-0",
    cost_wrong: float | None = None,
    cost_triage: float | None = None,
    blend_method: str = "linear",
) -> dict[str, Any]:
    """Kiểm dữ liệu, huấn luyện nhánh TF-IDF + nhánh E5, gộp + hiệu chuẩn OOF và ghi artifact."""
    if status not in STATUSES:
        raise TrainingError("status_invalid")
    if not _GIT_SHA.fullmatch(source_sha):
        raise TrainingError("source_sha_invalid")
    if not _IDENTIFIER.fullmatch(name) or not _IDENTIFIER.fullmatch(artifact_version):
        raise TrainingError("artifact_identity_invalid")
    if blend_method not in HYBRID_BLEND_METHODS:
        raise TrainingError("blend_method_invalid")
    if embedder is None and embedding_cache_dir is None:
        raise TrainingError("embedding_cache_dir_required")

    candidate = status == "candidate"
    costs = _costs(cost_wrong, cost_triage, candidate=candidate)
    dataset_manifest, manifest_bytes = _read_dataset_manifest(dataset_dir)
    _check_governance(dataset_manifest, candidate=candidate)
    rows = _load_rows(dataset_dir, dataset_manifest)
    _check_rows(rows)
    _check_coverage(rows)

    train_rows = [row for row in rows if row["split"] == "train"]
    validation_rows = [row for row in rows if row["split"] == "validation"]
    dev_rows = train_rows + validation_rows

    # 1. Nhánh TF-IDF (E1) — dùng đúng quy trình của train.py và khóa cùng sơ đồ GroupKFold.
    tfidf_config, _ = _select(train_rows, validation_rows, seed)
    tfidf_model, folds, n_splits = _calibrate(dev_rows, tfidf_config, seed)
    e1_oof = _out_of_fold(tfidf_model, dev_rows, folds)
    truth = np.asarray(_labels(dev_rows))
    classes = [str(label) for label in tfidf_model.classes_]
    class_to_index = {label: idx for idx, label in enumerate(classes)}
    y_dev_idx = np.asarray([class_to_index[label] for label in truth], dtype=np.int64)

    e1_pred = np.asarray(classes)[e1_oof.argmax(axis=1)]
    fallback_threshold = (
        _choose_threshold(e1_oof.max(axis=1), e1_pred == truth, *costs)
        if candidate
        else DEV_STUB_THRESHOLD
    )

    # 2. Nhánh ngữ nghĩa E5 (E3a) — chọn prefix & cấu hình tuyến tính trên validation.
    active_embedder = embedder if embedder is not None else _load_local_e5(embedding_cache_dir)
    prefix, e5_config, x_dev_e5 = _select_e5(
        active_embedder, train_rows, validation_rows, seed,
    )
    e5_head = _calibrate_e5(x_dev_e5, truth, e5_config, folds, seed)
    e5_oof = _align_proba(
        _out_of_fold_e5(e5_head, x_dev_e5, folds), e5_head.classes_, classes,
    )

    # 3. Trộn xác suất & hiệu chuẩn nhiệt độ 1 tham số trên OOF (không đụng test/challenge).
    tfidf_weight, temperature, blended_oof = _fit_blend_and_temperature(
        e1_oof, e5_oof, y_dev_idx, blend_method,
    )
    blended_pred = np.asarray(classes)[blended_oof.argmax(axis=1)]
    conf = blended_oof.max(axis=1)
    correct = blended_pred == truth
    threshold = _choose_threshold(conf, correct, *costs) if candidate else DEV_STUB_THRESHOLD

    oof_f1 = float(f1_score(truth, blended_pred, average="macro", zero_division=0))
    ece = calibration_report(conf.tolist(), correct.tolist())["ece"]
    coverage = float(np.mean(conf >= threshold))
    summary = (
        f"{status}: oof macro-F1 {oof_f1:.3f}, ECE {ece:.3f}, coverage {coverage:.2f}, "
        f"tau {threshold:.3f} (w={tfidf_weight:.1f}, T={temperature:.3f}, "
        f"fallback_tau={fallback_threshold:.3f})"
    )

    model_bytes = _dump(tfidf_model)
    e5_head_bytes = _dump(e5_head)
    folds_bytes = _folds_json(_groups(dev_rows), folds, n_splits)
    embedding_model = str(getattr(active_embedder, "model_name", PROFILE.model))
    embedding_revision = str(getattr(active_embedder, "model_revision", PROFILE.model_revision))
    embedding_dimension = int(x_dev_e5.shape[1])

    manifest = {
        "schemaVersion": SCHEMA_VERSION,
        "name": name,
        "version": artifact_version,
        "status": status,
        "preprocessingVersion": PREPROCESSING_VERSION,
        "sourceSha": source_sha,
        "classificationContractSha256": CONTRACT_SHA256,
        "environment": {
            "python": platform.python_version(),
            "sklearn": version("scikit-learn"),
            "numpy": version("numpy"),
            "joblib": version("joblib"),
        },
        "dataset": {
            "version": dataset_manifest["version"],
            "sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        },
        "splitSha256": _split_sha256(rows),
        "guidelineVersion": dataset_manifest["guidelineVersion"],
        "model": {
            "family": f"hybrid-tfidf-{tfidf_config[0]}-e5-{e5_config[0]}",
            "revision": embedding_revision,
            "seed": seed,
        },
        "calibration": {
            "method": f"{CALIBRATION_METHOD}+temperature",
            "splitOrFolds": f"groupkfold-{n_splits}",
        },
        "hybrid": {
            "headFile": E5_HEAD_FILE,
            "embeddingModel": embedding_model,
            "embeddingRevision": embedding_revision,
            "embeddingDimension": embedding_dimension,
            "textPrefix": prefix,
            "blendMethod": blend_method,
            "tfidfWeight": tfidf_weight,
            "temperature": temperature,
            "fallbackThreshold": fallback_threshold,
        },
        "thresholds": {"category": threshold},
        "files": {
            MODEL_FILE: hashlib.sha256(model_bytes).hexdigest(),
            E5_HEAD_FILE: hashlib.sha256(e5_head_bytes).hexdigest(),
            FOLDS_FILE: hashlib.sha256(folds_bytes).hexdigest(),
        },
        "evaluation": {"development": summary, "sealed": SEALED},
    }
    _write_hybrid(out_dir, model_bytes, e5_head_bytes, folds_bytes, manifest)
    return manifest


def _load_local_e5(cache_dir: Path | None) -> Any:
    assert cache_dir is not None
    from supportflow_ai.adapters.embedders.local_e5 import LocalE5Embedder

    return LocalE5Embedder(str(cache_dir))


def _encode_rows(embedder: Any, rows: list[dict[str, Any]], prefix: str) -> np.ndarray:
    texts = []
    for row in rows:
        base = compose_input(row["title"], row["description"], max_chars=MODEL_INPUT_MAX_CHARS)
        texts.append(f"{prefix}{base}" if base else prefix.strip())
    embed_one = getattr(embedder, "embed_one", None)
    model = getattr(embedder, "model", None)
    if model is not None and callable(getattr(model, "encode", None)):
        vectors = model.encode(
            texts, batch_size=32, normalize_embeddings=True,
            show_progress_bar=False, convert_to_numpy=True,
        )
        return np.asarray(vectors, dtype=np.float32)
    if callable(embed_one):
        return np.asarray([embed_one(text) for text in texts], dtype=np.float32)
    return np.asarray(embedder.embed_many(texts), dtype=np.float32)


def _linear_head(config: tuple[str, float, str | None], seed: int) -> Any:
    estimator, c, weight = config
    if estimator == "logreg":
        return LogisticRegression(C=c, class_weight=weight, max_iter=2000, random_state=seed)
    return LinearSVC(C=c, class_weight=weight, max_iter=5000, random_state=seed)


def _select_e5(
    embedder: Any,
    train_rows: list[dict[str, Any]],
    validation_rows: list[dict[str, Any]],
    seed: int,
) -> tuple[str, tuple[str, float, str | None], np.ndarray]:
    y_train = _labels(train_rows)
    y_val = _labels(validation_rows)
    best_score = -1.0
    best_prefix = _E5_PREFIXES[0]
    best_config = _E5_GRID[0]
    best_dev_x: np.ndarray | None = None

    for prefix in _E5_PREFIXES:
        x_train = _encode_rows(embedder, train_rows, prefix)
        x_val = _encode_rows(embedder, validation_rows, prefix)
        for config in _E5_GRID:
            clf = _linear_head(config, seed).fit(x_train, y_train)
            score = float(f1_score(y_val, clf.predict(x_val), average="macro", zero_division=0))
            if score > best_score:
                best_score = score
                best_prefix = prefix
                best_config = config
                best_dev_x = np.vstack([x_train, x_val])

    assert best_dev_x is not None
    return best_prefix, best_config, best_dev_x


def _calibrate_e5(
    x_dev: np.ndarray,
    y_dev: np.ndarray,
    config: tuple[str, float, str | None],
    folds: list[tuple[np.ndarray, np.ndarray]],
    seed: int,
) -> CalibratedClassifierCV:
    model = CalibratedClassifierCV(
        _linear_head(config, seed), cv=folds, method=CALIBRATION_METHOD,
    )
    try:
        model.fit(x_dev, y_dev)
    except ValueError as exc:
        raise TrainingError("e5_calibration_failed") from exc
    return model


def _out_of_fold_e5(
    model: CalibratedClassifierCV,
    x_dev: np.ndarray,
    folds: list[tuple[np.ndarray, np.ndarray]],
) -> np.ndarray:
    proba = np.zeros((len(x_dev), len(model.classes_)), dtype=np.float64)
    for fold_index, (_, test_index) in enumerate(folds):
        fold_model = model.calibrated_classifiers_[fold_index]
        proba[test_index] = fold_model.predict_proba(x_dev[test_index])
    return proba


def _align_proba(proba: np.ndarray, source_classes: Any, target_classes: list[str]) -> np.ndarray:
    source_index = {str(label): idx for idx, label in enumerate(source_classes)}
    order = [source_index[label] for label in target_classes]
    return np.asarray(proba[:, order], dtype=np.float64)


def _blend_and_scale_batch(
    p1: np.ndarray, p2: np.ndarray, weight: float, blend_method: str, temperature: float,
) -> np.ndarray:
    if blend_method == "logpool":
        logits = (
            weight * np.log(np.clip(p1, 1e-12, 1.0))
            + (1.0 - weight) * np.log(np.clip(p2, 1e-12, 1.0))
        ) / temperature
    else:
        combined = weight * p1 + (1.0 - weight) * p2
        logits = np.log(np.clip(combined, 1e-12, 1.0)) / temperature
    logits = logits - logits.max(axis=1, keepdims=True)
    exps = np.exp(logits)
    return exps / exps.sum(axis=1, keepdims=True)


def _fit_blend_and_temperature(
    e1_oof: np.ndarray,
    e5_oof: np.ndarray,
    y_dev_idx: np.ndarray,
    blend_method: str,
) -> tuple[float, float, np.ndarray]:
    rows_idx = np.arange(len(y_dev_idx))
    best_f1 = -1.0
    best_nll = float("inf")
    best_w = 0.6
    best_t = 1.0
    best_proba: np.ndarray | None = None

    for weight in _BLEND_WEIGHTS:
        def _nll(temp: float, w: float = weight) -> float:
            scaled = _blend_and_scale_batch(e1_oof, e5_oof, w, blend_method, temp)
            return -float(np.mean(np.log(np.clip(scaled[rows_idx, y_dev_idx], 1e-12, 1.0))))

        result = minimize_scalar(_nll, bounds=(0.15, 2.5), method="bounded")
        temp = float(result.x)
        proba = _blend_and_scale_batch(e1_oof, e5_oof, weight, blend_method, temp)
        nll = float(result.fun)
        macro_f1 = float(
            f1_score(y_dev_idx, proba.argmax(axis=1), average="macro", zero_division=0)
        )
        if (macro_f1 > best_f1 + 1e-4) or (abs(macro_f1 - best_f1) <= 1e-4 and nll < best_nll):
            best_f1, best_nll = macro_f1, nll
            best_w, best_t, best_proba = weight, temp, proba

    assert best_proba is not None
    return best_w, best_t, best_proba


def _write_hybrid(
    out_dir: Path,
    model_bytes: bytes,
    e5_head_bytes: bytes,
    folds_bytes: bytes,
    manifest: dict[str, Any],
) -> None:
    if out_dir.exists() and any(out_dir.iterdir()):
        raise TrainingError("output_dir_not_empty")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / MODEL_FILE).write_bytes(model_bytes)
    (out_dir / E5_HEAD_FILE).write_bytes(e5_head_bytes)
    (out_dir / FOLDS_FILE).write_bytes(folds_bytes)
    text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    (out_dir / MANIFEST_NAME).write_text(text, encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Huấn luyện ứng viên Hybrid E3b-Cal (TF-IDF + local-e5 + Temperature Scaling).",
    )
    parser.add_argument("--dataset", required=True, type=Path, help="Thư mục có MANIFEST.json")
    parser.add_argument("--out", required=True, type=Path, help="Thư mục artifact (phải trống)")
    parser.add_argument(
        "--embedding-cache-dir", required=True, type=Path,
        help="Thư mục cache offline của intfloat/multilingual-e5-small",
    )
    parser.add_argument("--status", choices=sorted(STATUSES), default="dev-stub")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--artifact-name", default="tfidf-e5-hybrid")
    parser.add_argument("--artifact-version", default="dev-0")
    parser.add_argument("--blend-method", choices=sorted(HYBRID_BLEND_METHODS), default="linear")
    parser.add_argument(
        "--cost-wrong", type=float, default=None,
        help="c_wrong theo AI-07. Bắt buộc khi --status candidate.",
    )
    parser.add_argument(
        "--cost-triage", type=float, default=None,
        help="c_triage theo AI-07. Bắt buộc khi --status candidate.",
    )
    args = parser.parse_args(argv)
    try:
        head, dirty = _git_state(REPO_ROOT)
        if dirty:
            if args.status == "candidate":
                raise TrainingError("candidate_requires_clean_tree")
            print(
                "warning: working tree has uncommitted changes; sourceSha does not cover them",
                file=sys.stderr,
            )
        manifest = train_hybrid_classifier(
            args.dataset, args.out, source_sha=head,
            embedding_cache_dir=args.embedding_cache_dir,
            seed=args.seed, status=args.status,
            name=args.artifact_name, artifact_version=args.artifact_version,
            cost_wrong=args.cost_wrong, cost_triage=args.cost_triage,
            blend_method=args.blend_method,
        )
    except TrainingError as exc:
        print(f"training rejected: {exc}", file=sys.stderr)
        return 2
    print(
        f"status={manifest['status']} version={manifest['version']} "
        f"sourceSha={manifest['sourceSha']} {manifest['evaluation']['development']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
