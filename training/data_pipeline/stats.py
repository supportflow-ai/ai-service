"""Thống kê: trùng chính xác có nhãn gốc mâu thuẫn, và báo cáo tiến độ theo Category.

- `exact_duplicate_label_conflicts` đếm cụm trùng chính xác (sau che PII và chuẩn hóa) và số cụm
  có nhãn gốc khác nhau. Dùng để quyết định có loại hay gộp các bản trùng.
- `progress_report` cho lãnh đạo nhóm biết đã thu, đã qua PII, đã gán A/B, đã phân xử so với mục
tiêu.
"""

from __future__ import annotations

from collections import defaultdict

from training.data_pipeline.preprocess import prepare
from training.data_pipeline.schema import CATEGORY_CODES
from training.data_pipeline.split import (
    CHALLENGE_GROUPS,
    CHALLENGE_TARGET,
    FOCUS_TO_CHALLENGE,
    TARGETS,
)

NO_CARD = "(không có thẻ)"


def exact_duplicate_label_conflicts(rows: list[dict], examples: int = 5) -> dict:
    """rows: {source_id, text, source_label}. Cụm trùng chính xác có ≥2 bản."""
    clusters: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        clusters[prepare(row["text"]).normalized].append(row)
    multi = [members for members in clusters.values() if len(members) > 1]
    conflicting = [m for m in multi if len({r["source_label"] for r in m}) > 1]
    return {
        "exact_clusters": len(multi),
        "rows_in_exact_clusters": sum(len(m) for m in multi),
        "conflicting_clusters": len(conflicting),
        "rows_in_conflicting_clusters": sum(len(m) for m in conflicting),
        "examples": [
            {
                "source_ids": [r["source_id"] for r in m],
                "source_labels": sorted({r["source_label"] for r in m}),
            }
            for m in sorted(conflicting, key=lambda m: -len(m))[:examples]
        ],
    }


def progress_report(
    records: list[dict],
    card_category: dict[str, str],
    card_focus: dict[str, str],
    annotated_a: set[str],
    annotated_b: set[str],
) -> dict:
    """Tiến độ theo Category so với mục tiêu. Bản tổng hợp (synthetic) không tính vào tiến độ."""
    human = [r for r in records if r["source"] != "synthetic"]
    per_category: dict[str, dict[str, int]] = {
        c: {
            "collected": 0,
            "pii_reviewed": 0,
            "annotated_a": 0,
            "annotated_b": 0,
            "adjudicated": 0,
            "gold": 0,
        }
        for c in (*CATEGORY_CODES, NO_CARD)
    }
    per_group = {g: 0 for g in CHALLENGE_GROUPS}
    for record in human:
        category = card_category.get(record.get("card_id") or "", NO_CARD)
        bucket = per_category[category]
        bucket["collected"] += 1
        bucket["pii_reviewed"] += record["pii_review_status"] == "reviewed"
        bucket["annotated_a"] += record["ticket_id"] in annotated_a
        bucket["annotated_b"] += record["ticket_id"] in annotated_b
        bucket["adjudicated"] += record["label_status"] == "adjudicated"
        bucket["gold"] += record["label_status"] == "gold"
        tag = FOCUS_TO_CHALLENGE.get(card_focus.get(record.get("card_id") or "", ""))
        if tag in per_group:
            per_group[tag] += 1
    targets = {
        "gold_test_per_category": TARGETS["test"],
        "gold_validation_per_category": TARGETS["validation"],
        "labeled_train_per_category": TARGETS["train"],
        "challenge_per_group": CHALLENGE_TARGET,
    }
    return {
        "human_records": len(human),
        "per_category": per_category,
        "challenge_groups": per_group,
        "targets": targets,
        "note": "Mục tiêu là ESTIMATE của nhóm (prompt mục 9). Thiếu hụt phải ghi, không bù "
        "bằng dữ liệu sinh.",
    }
