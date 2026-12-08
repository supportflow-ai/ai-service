"""Huấn luyện ứng viên E1 (TF-IDF + LR hoặc LinearSVC) và ghi artifact schemaVersion 2.

Chạy ngoài image runtime (TL05 §1–4, TL06 §3–4). Trainer kiểm dữ liệu trước khi huấn luyện
và từ chối khi sai. Chọn cấu hình trên `validation` (fit trên `train`). Mô hình cuối fit trên
`train` và `validation`, rồi hiệu chuẩn sigmoid theo fold nhóm (GroupKFold trên
`split_group_id`). Điểm out-of-fold dùng để báo ECE và chọn ngưỡng τ theo chi phí kỳ vọng.
`test` và `challenge` chỉ được đọc để kiểm rò rỉ nhóm.

LinearSVC luôn qua hiệu chuẩn, vì provider cần `predict_proba`. Điểm chỉ được phát khi artifact
là `candidate`, theo quy tắc của provider. Ngưỡng τ của `candidate` cần chi phí AI-07 từ CLI.
`dev-stub` dùng τ tạm 0.0.

Chạy từ gốc repo:
    python -m training.classifier.train --dataset <thư mục dữ liệu> --out <thư mục artifact>
Thêm `--status candidate --cost-wrong <c_wrong> --cost-triage <c_triage>` khi đã có phê duyệt AI-06
và giá trị AI-07.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import platform
import re
import subprocess
import sys
from collections import defaultdict
from collections.abc import Sequence
from importlib.metadata import version
from pathlib import Path, PurePosixPath
from typing import Any

import joblib
import numpy as np
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.svm import LinearSVC

from evaluation.metrics import calibration_report
from supportflow_ai.adapters.classifiers.ml.artifact import MANIFEST_NAME, SCHEMA_VERSION
from supportflow_ai.adapters.classifiers.ml.contract_pin import CONTRACT_SHA256
from supportflow_ai.adapters.classifiers.ml.provider import MODEL_FILE
from supportflow_ai.adapters.classifiers.ml.text import PREPROCESSING_VERSION, model_input
from supportflow_ai.domain.classification import Category

REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET_MANIFEST = "MANIFEST.json"
FOLDS_FILE = "folds.json"
SPLITS = frozenset({"train", "validation", "calibration", "test", "challenge"})
STATUSES = frozenset({"dev-stub", "candidate"})
# Dữ liệu dịch hoặc tổng hợp chỉ được vào train (TL04 §1–2, ml-classifier-plan.md mục 6.1).
TRAIN_ONLY_SOURCES = frozenset({"synthetic", "public_translated"})
GOVERNANCE_FIELDS = (
    "version", "guidelineVersion", "source", "licenseOrApproval",
    "owner", "access", "retention", "deidentification",
)
TAXONOMY = frozenset(item.value for item in Category)
SEVERITY_VALUES = frozenset({"Low", "Medium", "High"})
SEALED = "CHƯA ĐO"
DEFAULT_SEED = 20261120
N_SPLITS = 5
CALIBRATION_METHOD = "sigmoid"
# Ngưỡng tạm cho dev-stub: 0.0 nghĩa là không bỏ gợi ý. Ngưỡng candidate lấy từ chi phí AI-07.
DEV_STUB_THRESHOLD = 0.0
_GIT_SHA = re.compile(r"[0-9a-f]{40}")
_IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")  # cùng quy tắc với artifact.py
# Lưới siêu tham số chọn trên validation. Thứ tự cố định để kết quả tái lập.
_GRID = tuple(
    (estimator, word, char, c, weight)
    for estimator in ("logreg", "linearsvc")
    for word in ((1, 1), (1, 2))
    for char in ((2, 4), (1, 3))
    for c in (0.5, 2.0, 8.0)
    for weight in (None, "balanced")
)


class TrainingError(ValueError):
    """Dữ liệu hoặc tham số không đạt kiểm tra. Mã lỗi không chứa nội dung phiếu."""


def train_classifier(
    dataset_dir: Path,
    out_dir: Path,
    *,
    source_sha: str,
    seed: int = DEFAULT_SEED,
    status: str = "dev-stub",
    name: str = "tfidf-lr",
    artifact_version: str = "dev-0",
    cost_wrong: float | None = None,
    cost_triage: float | None = None,
) -> dict[str, Any]:
    """Kiểm dữ liệu, huấn luyện, hiệu chuẩn, ghi artifact. Trả về manifest đã ghi."""
    if status not in STATUSES:
        raise TrainingError("status_invalid")
    if not _GIT_SHA.fullmatch(source_sha):
        raise TrainingError("source_sha_invalid")
    if not _IDENTIFIER.fullmatch(name) or not _IDENTIFIER.fullmatch(artifact_version):
        raise TrainingError("artifact_identity_invalid")
    candidate = status == "candidate"
    costs = _costs(cost_wrong, cost_triage, candidate=candidate)
    dataset_manifest, manifest_bytes = _read_dataset_manifest(dataset_dir)
    _check_governance(dataset_manifest, candidate=candidate)
    rows = _load_rows(dataset_dir, dataset_manifest)
    _check_rows(rows)
    _check_coverage(rows)

    train_rows = [row for row in rows if row["split"] == "train"]
    validation_rows = [row for row in rows if row["split"] == "validation"]
    config, validation_score = _select(train_rows, validation_rows, seed)
    dev_rows = train_rows + validation_rows
    model, folds, n_splits = _calibrate(dev_rows, config, seed)
    proba = _out_of_fold(model, dev_rows, folds)
    truth = np.asarray(_labels(dev_rows))
    predicted = np.asarray(model.classes_)[proba.argmax(axis=1)]
    conf, correct = proba.max(axis=1), predicted == truth
    threshold = _choose_threshold(conf, correct, *costs) if candidate else DEV_STUB_THRESHOLD

    model_bytes = _dump(model)
    folds_bytes = _folds_json(_groups(dev_rows), folds, n_splits)
    oof_f1 = float(f1_score(truth, predicted, average="macro", zero_division=0))
    ece = calibration_report(conf.tolist(), correct.tolist())["ece"]
    coverage = float(np.mean(conf >= threshold))
    summary = (
        f"{status}: oof macro-F1 {oof_f1:.3f}, ECE {ece:.3f}, coverage {coverage:.2f}, "
        f"tau {threshold:.3f}"
    )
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
        "model": {"family": f"tfidf-{config[0]}", "revision": "n/a", "seed": seed},
        "calibration": {"method": CALIBRATION_METHOD, "splitOrFolds": f"groupkfold-{n_splits}"},
        "thresholds": {"category": threshold},
        "files": {
            MODEL_FILE: hashlib.sha256(model_bytes).hexdigest(),
            FOLDS_FILE: hashlib.sha256(folds_bytes).hexdigest(),
        },
        "evaluation": {"development": summary, "sealed": SEALED},
    }
    _write(out_dir, model_bytes, folds_bytes, manifest)
    return manifest


def _read_dataset_manifest(dataset_dir: Path) -> tuple[dict[str, Any], bytes]:
    path = dataset_dir / DATASET_MANIFEST
    if not path.is_file():
        raise TrainingError("dataset_manifest_missing")
    data = path.read_bytes()
    try:
        manifest = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TrainingError("dataset_manifest_invalid") from exc
    if not isinstance(manifest, dict):
        raise TrainingError("dataset_manifest_invalid")
    return manifest, data


def _check_governance(manifest: dict[str, Any], *, candidate: bool) -> None:
    for field in GOVERNANCE_FIELDS:
        if not _is_text(manifest.get(field)):
            raise TrainingError(f"dataset_governance_missing:{field}")
    # artifact.py giới hạn 128 ký tự cho hai trường này; vượt quá thì artifact sẽ không nạp được.
    if any(len(manifest[field]) > 128 for field in ("version", "guidelineVersion")):
        raise TrainingError("dataset_governance_too_long")
    if candidate and not _is_text(manifest.get("approvalAI06")):
        raise TrainingError("candidate_requires_ai06_approval")


def _load_rows(dataset_dir: Path, manifest: dict[str, Any]) -> list[dict[str, Any]]:
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise TrainingError("dataset_files_invalid")
    for path in dataset_dir.glob("*.jsonl"):
        if path.name not in files:
            raise TrainingError("dataset_unlisted_file")
    rows: list[dict[str, Any]] = []
    for name in sorted(files):
        info = files[name]
        if (
            PurePosixPath(name).name != name
            or not name.endswith(".jsonl")
            or not isinstance(info, dict)
            or not isinstance(info.get("sha256"), str)
        ):
            raise TrainingError("dataset_files_invalid")
        path = dataset_dir / name
        if not path.is_file():
            raise TrainingError("dataset_file_missing")
        # Băm và phân tích cùng một lần đọc, không đọc lại sau khi băm (như artifact.py).
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != info["sha256"]:
            raise TrainingError("dataset_sha_mismatch")
        file_rows = _parse_jsonl(data, name)
        if "samples" in info and info["samples"] != len(file_rows):
            raise TrainingError("dataset_sample_count_mismatch")
        rows.extend(file_rows)
    return rows


def _parse_jsonl(data: bytes, name: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        lines = data.decode("utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise TrainingError(f"dataset_encoding_invalid:{name}") from exc
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise TrainingError(f"row_json_invalid:{name}:{number}") from exc
        if not isinstance(row, dict):
            raise TrainingError(f"row_json_invalid:{name}:{number}")
        rows.append(row)
    return rows


def _check_rows(rows: list[dict[str, Any]]) -> None:
    seen_ids: set[str] = set()
    groups: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        row_id, split, group = row.get("id"), row.get("split"), row.get("split_group_id")
        category, source = row.get("category"), row.get("source", "")
        if not _is_text(row_id) or row_id in seen_ids:
            raise TrainingError("row_id_invalid")
        seen_ids.add(row_id)
        if not _is_text(split) or split not in SPLITS:
            raise TrainingError("row_split_invalid")
        if not _is_text(group):
            raise TrainingError("row_group_missing")
        groups[group].add(split)
        if not isinstance(row.get("title"), str) or not isinstance(row.get("description"), str):
            raise TrainingError("row_text_invalid")
        if not _is_text(category) or category not in TAXONOMY:
            raise TrainingError("row_category_invalid")
        for field in ("impact", "urgency"):
            value = row.get(field)
            if value is not None and (not isinstance(value, str) or value not in SEVERITY_VALUES):
                raise TrainingError("row_severity_invalid")
        if not isinstance(source, str):
            raise TrainingError("row_source_invalid")
        if source in TRAIN_ONLY_SOURCES and split != "train":
            raise TrainingError("train_only_source_outside_train")
    if any(len(splits) > 1 for splits in groups.values()):
        raise TrainingError("split_group_leak")


def _check_coverage(rows: list[dict[str, Any]]) -> None:
    # Dữ liệu tổng hợp chỉ ở train nên validation luôn có dữ liệu không tổng hợp. Vì vậy "candidate
    # chỉ có tổng hợp" không cần nhánh riêng: không thể đạt tới đây.
    splits = {row["split"] for row in rows}
    if not {"train", "validation"} <= splits:
        raise TrainingError("split_missing")
    train_categories = {row["category"] for row in rows if row["split"] == "train"}
    if len(train_categories) < 2:
        raise TrainingError("train_classes_insufficient")


def _costs(cost_wrong: float | None, cost_triage: float | None, *, candidate: bool) -> tuple:
    """Chi phí AI-07. Candidate bắt buộc có; dev-stub không dùng nên bỏ qua."""
    if cost_wrong is None or cost_triage is None:
        if candidate:
            raise TrainingError("candidate_requires_ai07_costs")
        return 0.0, 0.0
    if not all(math.isfinite(value) and value >= 0 for value in (cost_wrong, cost_triage)):
        raise TrainingError("cost_invalid")
    return float(cost_wrong), float(cost_triage)


def _choose_threshold(
    conf: np.ndarray, correct: np.ndarray, cost_wrong: float, cost_triage: float,
) -> float:
    """τ có chi phí kỳ vọng nhỏ nhất trên OOF: c_wrong × rủi ro + c_triage × (1 − coverage).

    Rủi ro chọn lọc là tỷ lệ sai trong các mẫu có điểm ≥ τ. Không mẫu nào được chọn thì rủi ro là 0.
    Hòa thì lấy τ nhỏ hơn, để kết quả tái lập được.
    """
    best_cost: float | None = None
    best_tau = DEV_STUB_THRESHOLD
    for tau in sorted({0.0, 1.0, *map(float, conf)}):
        answered = conf >= tau
        count = int(answered.sum())
        risk = float((answered & ~correct).sum() / count) if count else 0.0
        cost = cost_wrong * risk + cost_triage * (1.0 - count / len(conf))
        if best_cost is None or cost < best_cost:
            best_cost, best_tau = cost, tau
    return best_tau


def _calibrate(
    dev_rows: list[dict[str, Any]], config: tuple, seed: int,
) -> tuple[CalibratedClassifierCV, list[tuple[np.ndarray, np.ndarray]], int]:
    """Hiệu chuẩn sigmoid theo fold nhóm. Mỗi fold hiệu chuẩn trên phần không dùng để fit."""
    groups = _groups(dev_rows)
    n_splits = min(N_SPLITS, len(set(groups)))
    texts, labels = _texts(dev_rows), _labels(dev_rows)
    folds = list(GroupKFold(n_splits=n_splits).split(texts, labels, groups))
    # shortcut: ensemble giữ 5 bản theo fold nên artifact lớn và suy luận chậm hơn một mô hình. Nâng
    # (ensemble=False) khi p95 đo trên máy đích vượt ngân sách AI-07.
    model = CalibratedClassifierCV(_pipeline(config, seed), cv=folds, method=CALIBRATION_METHOD)
    try:
        model.fit(texts, labels)
    except ValueError as exc:
        raise TrainingError("calibration_failed") from exc
    return model, folds, n_splits


def _out_of_fold(
    model: CalibratedClassifierCV,
    dev_rows: list[dict[str, Any]],
    folds: list[tuple[np.ndarray, np.ndarray]],
) -> np.ndarray:
    """Xác suất ngoài fold: mỗi mẫu được chấm bởi bản đã hiệu chuẩn chưa thấy nhóm của nó."""
    texts = _texts(dev_rows)
    proba = np.zeros((len(dev_rows), len(model.classes_)))
    for fold_index, (_, test_index) in enumerate(folds):
        fold_model = model.calibrated_classifiers_[fold_index]
        proba[test_index] = fold_model.predict_proba([texts[i] for i in test_index])
    return proba


def _select(
    train_rows: list[dict[str, Any]], validation_rows: list[dict[str, Any]], seed: int,
) -> tuple[tuple, float]:
    """Chọn cấu hình có macro-F1 cao nhất trên validation. Hòa thì lấy cấu hình đứng trước."""
    best_config: tuple | None = None
    best_score = -1.0
    for config in _GRID:
        pipeline = _pipeline(config, seed).fit(_texts(train_rows), _labels(train_rows))
        score = _macro_f1(pipeline, validation_rows)
        if best_config is None or score > best_score:
            best_config, best_score = config, score
    assert best_config is not None  # _GRID không rỗng
    return best_config, best_score


def _pipeline(config: tuple, seed: int) -> Pipeline:
    estimator, word_range, char_range, c, weight = config
    features = FeatureUnion([
        ("word", TfidfVectorizer(analyzer="word", ngram_range=word_range)),
        ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=char_range)),
    ])
    if estimator == "logreg":
        classifier = LogisticRegression(C=c, class_weight=weight, max_iter=2000, random_state=seed)
    else:
        classifier = LinearSVC(C=c, class_weight=weight, max_iter=5000, random_state=seed)
    return Pipeline([("features", features), ("clf", classifier)])


def _macro_f1(pipeline: Pipeline, rows: list[dict[str, Any]]) -> float:
    predicted = pipeline.predict(_texts(rows))
    return float(f1_score(_labels(rows), predicted, average="macro", zero_division=0))


def _texts(rows: list[dict[str, Any]]) -> list[str]:
    # Cùng hàm với provider ml khi suy luận: đây là đầu vào duy nhất của mô hình.
    return [model_input(row["title"], row["description"]) for row in rows]


def _labels(rows: list[dict[str, Any]]) -> list[str]:
    return [row["category"] for row in rows]


def _groups(rows: list[dict[str, Any]]) -> list[str]:
    return [row["split_group_id"] for row in rows]


def _folds_json(
    groups: list[str], folds: list[tuple[np.ndarray, np.ndarray]], n_splits: int,
) -> bytes:
    """Sơ đồ fold để tái lập: mỗi nhóm nằm đúng một fold, lưu trong artifact và được băm."""
    assignment: dict[str, int] = {}
    for fold_index, (_, test_index) in enumerate(folds):
        for index in test_index:
            assignment[groups[index]] = fold_index
    payload = {"nSplits": n_splits, "groupToFold": dict(sorted(assignment.items()))}
    return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _split_sha256(rows: list[dict[str, Any]]) -> str:
    table = {row["split_group_id"]: row["split"] for row in rows}
    canonical = json.dumps(sorted(table.items()), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _dump(model: Any) -> bytes:
    buffer = io.BytesIO()
    joblib.dump(model, buffer)
    return buffer.getvalue()


def _write(
    out_dir: Path, model_bytes: bytes, folds_bytes: bytes, manifest: dict[str, Any],
) -> None:
    if out_dir.exists() and any(out_dir.iterdir()):
        raise TrainingError("output_dir_not_empty")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / MODEL_FILE).write_bytes(model_bytes)
    (out_dir / FOLDS_FILE).write_bytes(folds_bytes)
    text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    (out_dir / MANIFEST_NAME).write_text(text, encoding="utf-8")


def _is_text(value: object) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _git_state(repo_root: Path) -> tuple[str, bool]:
    """SHA HEAD và cờ có thay đổi chưa commit. Lỗi git thì từ chối, không đoán SHA."""
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo_root, capture_output=True, text=True, check=True,
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain"], cwd=repo_root, capture_output=True, text=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise TrainingError("git_state_unavailable") from exc
    return head, bool(status.strip())


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Huấn luyện ứng viên E1 (TF-IDF + LR/LinearSVC).")
    parser.add_argument("--dataset", required=True, type=Path, help="Thư mục có MANIFEST.json")
    parser.add_argument("--out", required=True, type=Path, help="Thư mục artifact (phải trống)")
    parser.add_argument("--status", choices=sorted(STATUSES), default="dev-stub")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--artifact-version", default="dev-0")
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
            print("warning: working tree has uncommitted changes; sourceSha does not cover them",
                  file=sys.stderr)
        manifest = train_classifier(
            args.dataset, args.out, source_sha=head, seed=args.seed, status=args.status,
            artifact_version=args.artifact_version,
            cost_wrong=args.cost_wrong, cost_triage=args.cost_triage,
        )
    except TrainingError as exc:
        print(f"training rejected: {exc}", file=sys.stderr)
        return 2
    print(f"status={manifest['status']} version={manifest['version']} "
          f"sourceSha={manifest['sourceSha']} {manifest['evaluation']['development']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
