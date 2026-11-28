"""Chia tập theo nhóm `split_group_id` (prompt mục 9). Tái lập theo seed.

Quy tắc:
- Không chia ngẫu nhiên từng dòng. Cả nhóm (thẻ hoặc cụm gần trùng) nằm cùng một tập.
- Tập đánh giá (validation, calibration, test, challenge) chỉ nhận gold từ nguồn thật hoặc khảo
  sát, cùng Category trong nhóm, và mọi thành viên có nhãn gold.
- `public_translated`, `synthetic` và `single_author_pilot` không bao giờ vào tập đánh giá (D15).
  Biến thể của cha thuộc tập đánh giá bị loại và ghi lý do.
- Thứ tự xử lý nhóm theo hash(seed, nhóm), không theo thứ tự đầu vào.
- Các mục tiêu số lượng là ESTIMATE của nhóm (prompt mục 9). Chỉ dùng để đánh giá thiếu hụt, không
  dùng để tự sinh dữ liệu.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict

from training.data_pipeline.schema import CATEGORY_CODES, TRAIN_ONLY_SOURCE_VALUES

# Mục tiêu tối thiểu theo Category (prompt mục 9, ESTIMATE). Validation: 15–20; dùng 15 làm tối
# thiểu.
TARGETS: dict[str, int] = {"train": 50, "validation": 15, "test": 30}
CHALLENGE_TARGET = 10  # tối thiểu mỗi nhóm lỗi
CHALLENGE_GROUPS: tuple[str, ...] = (
    "Không dấu",
    "Code-switching",
    "Nhiều ý định",
    "Gần nhau",
    "Thiếu bối cảnh",
    "Nhạy cảm",
    "Prompt injection",
)
# variation_focus trong scenario_cards.csv -> nhóm lỗi challenge. Nhóm chưa có thẻ sẽ thiếu hụt.
FOCUS_TO_CHALLENGE: dict[str, str] = {
    "không dấu": "Không dấu",
    "code-switching": "Code-switching",
    "nhiều ý định": "Nhiều ý định",
    "thiếu ngữ cảnh": "Thiếu bối cảnh",
    "gần nhau": "Gần nhau",
    "nhạy cảm": "Nhạy cảm",
    "prompt injection": "Prompt injection",
}
EVAL_SPLITS = ("validation", "test", "challenge")
EVAL_SOURCES = frozenset({"real", "surveyed"})


def _rank(seed: int, key: str) -> str:
    return hashlib.sha256(f"{seed}|{key}".encode()).hexdigest()


def default_quotas(categories: tuple[str, ...] = CATEGORY_CODES) -> dict[str, dict[str, int]]:
    """Mục tiêu mặc định cho validation và test theo từng Category. Calibration không có mục "
    "tiêu."""
    return {
        "validation": {c: TARGETS["validation"] for c in categories},
        "test": {c: TARGETS["test"] for c in categories},
    }


def split_fingerprint(assignment: dict[str, str]) -> str:
    text = "\n".join(f"{tid}\t{split}" for tid, split in sorted(assignment.items()))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _eval_target(
    humans: list[dict],
    card_focus: dict[str, str],
    remaining: dict[str, dict[str, int]],
    challenge_remaining: dict[str, int],
) -> tuple[str, str, int] | None:
    if not humans:
        return None
    if any(
        r["label_status"] != "gold"
        or r["source"] not in EVAL_SOURCES
        or r.get("category_label") is None
        for r in humans
    ):
        return None
    categories = {r["category_label"] for r in humans}
    if len(categories) != 1:
        return None
    category = categories.pop()
    tags = {FOCUS_TO_CHALLENGE.get(card_focus.get(r.get("card_id") or "", "")) for r in humans}
    if len(tags) == 1 and None not in tags:
        tag = tags.pop()
        if challenge_remaining.get(tag, 0) > 0:
            return ("challenge", tag, len(humans))
    for split in ("test", "validation", "calibration"):
        if remaining.get(split, {}).get(category, 0) > 0:
            return (split, category, len(humans))
    return None


def assign_splits(
    records: list[dict],
    *,
    seed: int,
    card_focus: dict[str, str],
    quotas: dict[str, dict[str, int]],
    challenge_target: int = CHALLENGE_TARGET,
) -> dict:
    """Gán từng bản ghi vào một tập. Trả về phân công, bản ghi bị loại và thiếu hụt.

    Kết quả là hàm thuần của (bản ghi, seed, thẻ, mục tiêu): không phụ thuộc thứ tự đầu vào.
    """
    ordered = sorted(records, key=lambda r: r["ticket_id"])
    groups: dict[str, list[dict]] = defaultdict(list)
    for record in ordered:
        groups[record["split_group_id"]].append(record)

    remaining = {split: dict(counts) for split, counts in quotas.items()}
    challenge_remaining = {group: challenge_target for group in CHALLENGE_GROUPS}
    assignment: dict[str, str] = {}
    eval_parents: set[str] = set()
    unlabelled: list[str] = []

    for group in sorted(groups, key=lambda g: _rank(seed, g)):
        members = groups[group]
        humans = [r for r in members if r["source"] != "synthetic"]
        target = _eval_target(humans, card_focus, remaining, challenge_remaining)
        if target is not None:
            split, key, count = target
            if any(r["source"] in TRAIN_ONLY_SOURCE_VALUES for r in humans):
                raise ValueError("nguồn chỉ được ở train nhưng bị gán vào tập đánh giá")
            if split == "challenge":
                challenge_remaining[key] -= count
            else:
                remaining[split][key] -= count
            for record in humans:
                assignment[record["ticket_id"]] = split
                eval_parents.add(record["ticket_id"])
            continue
        for record in members:
            if record["source"] == "synthetic":
                continue
            if record.get("category_label") is None:
                unlabelled.append(record["ticket_id"])
                continue
            assignment[record["ticket_id"]] = "train"

    dropped: list[dict[str, str]] = []
    for record in ordered:
        if record["source"] != "synthetic":
            continue
        parent = record.get("parent_id")
        if parent in eval_parents:
            dropped.append({"ticket_id": record["ticket_id"], "reason": "cha thuộc tập đánh giá"})
        elif record.get("category_label") is not None:
            assignment[record["ticket_id"]] = "train"
        else:
            unlabelled.append(record["ticket_id"])

    shortage = {
        split: {cat: max(0, n) for cat, n in counts.items() if n > 0}
        for split, counts in remaining.items()
    }
    return {
        "assignment": assignment,
        "dropped": dropped,
        "unlabelled": sorted(unlabelled),
        "shortage": {k: v for k, v in shortage.items() if v},
        "challenge_shortage": {g: n for g, n in challenge_remaining.items() if n > 0},
        "fingerprint": split_fingerprint(assignment),
    }
