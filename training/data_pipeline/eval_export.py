"""Chuyển v1 đã đóng băng sang JSONL mà runner đánh giá đọc (`evaluation/run_classification.py`).

Ánh xạ trường theo `docs/data/data_contract.md` mục 9 và `evaluation/DATASET.md`. Tên split giữ
nguyên như v1 (`validation`, `challenge`), chưa đổi sang `gold` vì ánh xạ đó còn `[cần duyệt]`.
Tập `test` được niêm phong nên hàm này từ chối đọc nó. Tập `train` không dùng để đánh giá.
"""

from __future__ import annotations

import json
from pathlib import Path

from supportflow_ai.domain.classification import Category, Impact, Urgency
from training.data_pipeline.quality import verify_manifest
from training.data_pipeline.schema import TRAIN_ONLY_SOURCE_VALUES
from training.data_pipeline.store import sha256_file

DEFAULT_SPLITS = ("validation", "challenge")
EVALUATION_SPLITS = frozenset({"validation", "challenge", "calibration"})
SEALED_SPLITS = frozenset({"test"})
EVAL_FILE = "v1_eval.jsonl"
TRAIN_ONLY_SOURCES = TRAIN_ONLY_SOURCE_VALUES

# Tên trường của runner -> tên trường của schema v1.
ROW_MAP = {
    "id": "ticket_id",
    "title": "text_title",
    "description": "text_description",
    "category": "category_label",
    "impact": "impact_label",
    "urgency": "urgency_label",
    "split": "split",
    "split_group_id": "split_group_id",
    "source": "source",
}
OPTIONAL_FIELDS = frozenset({"impact", "urgency"})
CATEGORIES = frozenset(item.value for item in Category)
SEVERITY = frozenset(item.value for item in Impact) | frozenset(item.value for item in Urgency)


def export_for_runner(
    v1_dir: Path, out_dir: Path, splits: tuple[str, ...] = DEFAULT_SPLITS,
) -> dict:
    requested = set(splits)
    if not requested:
        raise RuntimeError("Chưa chọn tập đánh giá")
    sealed = requested & SEALED_SPLITS
    if sealed:
        raise RuntimeError(f"Tập {sorted(sealed)} đang niêm phong, chưa được mở để đánh giá")
    unknown = requested - EVALUATION_SPLITS
    if unknown:
        raise RuntimeError(f"Tập không dùng để đánh giá: {sorted(unknown)}")
    problems = verify_manifest(v1_dir)
    if problems:
        raise RuntimeError(f"v1 không khớp MANIFEST: {problems}")
    if out_dir.exists() and any(out_dir.iterdir()):
        raise RuntimeError(f"Thư mục đích không trống: {out_dir}")

    lines: list[str] = []
    seen_ids: set[str] = set()
    counts: dict[str, int] = {}
    for split in splits:
        path = v1_dir / f"{split}.jsonl"
        if not path.is_file():
            raise RuntimeError(f"Thiếu {split}.jsonl trong v1")
        for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            row = json.loads(raw)
            where = f"{split}.jsonl:{number}"
            if row["split"] != split:
                raise RuntimeError(f"{where}: trường split không khớp tên tệp")
            if row["source"] in TRAIN_ONLY_SOURCES:
                raise RuntimeError(f"{where}: nguồn {row['source']} chỉ được ở train")
            mapped = {
                dst: (row.get(name) or None) if dst in OPTIONAL_FIELDS else row[name]
                for dst, name in ROW_MAP.items()
            }
            if mapped["category"] not in CATEGORIES:
                raise RuntimeError(f"{where}: Category ngoài taxonomy v1: {mapped['category']!r}")
            for field in ("impact", "urgency"):
                if mapped[field] is not None and mapped[field] not in SEVERITY:
                    raise RuntimeError(f"{where}: {field} không hợp lệ: {mapped[field]!r}")
            if mapped["id"] in seen_ids:
                raise RuntimeError(f"{where}: id trùng {mapped['id']}")
            seen_ids.add(mapped["id"])
            lines.append(json.dumps(mapped, ensure_ascii=False))
            counts[split] = counts.get(split, 0) + 1
    if not lines:
        raise RuntimeError("Không có dòng nào để đánh giá")

    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / EVAL_FILE
    # write_bytes để giữ đúng byte đã băm (write_text trên Windows đổi \n thành \r\n).
    path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    v1 = json.loads((v1_dir / "MANIFEST.json").read_text(encoding="utf-8"))
    manifest = {
        "version": v1["data_version"],
        "splits": counts,
        "files": {EVAL_FILE: {"sha256": sha256_file(path), "samples": len(lines)}},
    }
    (out_dir / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest
