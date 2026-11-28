"""Chuẩn bị lượt gán mù thứ hai từ một lô đã gán ở lượt trước.

Xáo trộn thứ tự dòng bằng seed, xóa mọi cột do người gán điền (nhãn, hạ tầng, cờ, ghi chú),
đặt `annotator_id` theo mã của lượt hiện tại. Giữ nguyên `sample_id` và văn bản. Seed do người
điều phối giữ riêng để tái lập thứ tự. Không ghi seed vào file gán nhãn.
"""

from __future__ import annotations

import csv
import random
from pathlib import Path

from training.data_pipeline.labeling import ANNOTATION_COLUMNS

KEEP_COLUMNS = ("sample_id", "text_title", "text_description")
ENTRY_COLUMNS = tuple(c for c in ANNOTATION_COLUMNS if c not in {"annotator_id", *KEEP_COLUMNS})


def blind_pass(src: Path, out: Path, *, annotator_id: str, seed: int) -> dict:
    with src.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != ANNOTATION_COLUMNS:
            raise RuntimeError("Lô không đúng schema gán nhãn")
        rows = list(reader)
    if not rows:
        raise RuntimeError("Lô rỗng")
    sample_ids = [row["sample_id"] for row in rows]
    if len(sample_ids) != len(set(sample_ids)):
        raise RuntimeError("sample_id trùng trong lô")
    if not annotator_id.strip():
        raise RuntimeError("Thiếu annotator_id của lượt hiện tại")
    if out.exists():
        raise RuntimeError(f"Tệp đích đã tồn tại: {out}")

    order = list(rows)
    random.Random(seed).shuffle(order)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=ANNOTATION_COLUMNS)
        writer.writeheader()
        for row in order:
            fresh = {column: "" for column in ANNOTATION_COLUMNS}
            for column in KEEP_COLUMNS:
                fresh[column] = row[column]
            fresh["annotator_id"] = annotator_id.strip()
            writer.writerow(fresh)
    return {"rows": len(order), "annotator_id": annotator_id.strip()}
