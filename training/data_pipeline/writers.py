"""Người viết ngoài nhóm (bí danh W-...): phân bổ thẻ và kiểm tập trung mẫu.

Người viết không phải thành viên nhóm. Mỗi người viết nhiều ticket. Danh sách bí danh nằm ở
roster riêng (ngoài repo). Ánh xạ bí danh sang người thật không được lưu trong repo.
"""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict

from training.data_pipeline.sources import WRITER_ID_RE


def _rank(seed: int, key: str) -> str:
    return hashlib.sha256(f"{seed}|{key}".encode()).hexdigest()


def assign_cards(
    cards: list[dict[str, str]], roster: list[str], per_card: int, seed: int
) -> tuple[list[dict[str, str]], dict]:
    """Gán mỗi thẻ cho `per_card` người viết. Cân tải; ưu tiên người chưa viết Category đó.

    Deterministic theo seed. Trả về (phân công, báo cáo). Báo cáo kiểm: mỗi thẻ có đủ người viết,
    mỗi người phủ bao nhiêu Category, tải chênh lệch.
    """
    bad = [w for w in roster if not WRITER_ID_RE.match(w)]
    if bad:
        raise ValueError(f"Bí danh không đúng dạng W-xxxx: {bad[:5]}")
    if len(set(roster)) != len(roster):
        raise ValueError("Roster có bí danh trùng")
    if len(roster) < per_card:
        raise ValueError(f"Cần ít nhất {per_card} người viết, hiện có {len(roster)}")

    load: Counter[str] = Counter({w: 0 for w in roster})
    covered: dict[str, set[str]] = defaultdict(set)
    assignments: list[dict[str, str]] = []
    for card in sorted(cards, key=lambda c: c["card_id"]):
        category = card["category_expected"]
        chosen: list[str] = []
        for _ in range(per_card):
            pool = [w for w in roster if w not in chosen]
            pick = min(
                pool,
                key=lambda w: (
                    load[w],
                    category in covered[w],
                    _rank(seed, f"{w}|{card['card_id']}"),
                ),
            )
            chosen.append(pick)
            load[pick] += 1
            covered[pick].add(category)
            assignments.append(
                {
                    "writer_id": pick,
                    "card_id": card["card_id"],
                    "category_expected": category,
                    "status": "todo",
                }
            )

    writers_per_card = Counter(a["card_id"] for a in assignments)
    categories_per_writer = {w: len(covered[w]) for w in roster}
    report = {
        "cards": len(cards),
        "writers": len(roster),
        "per_card": per_card,
        "cards_below_required_writers": sorted(
            c["card_id"] for c in cards if writers_per_card[c["card_id"]] < per_card
        ),
        "cards_per_writer": dict(sorted(load.items())),
        "categories_per_writer": dict(sorted(categories_per_writer.items())),
        "min_categories_per_writer": min(categories_per_writer.values()),
        "load_spread": max(load.values()) - min(load.values()),
    }
    return assignments, report


def writer_shares(records: list[dict]) -> dict[str, float]:
    """Tỷ lệ mỗi người viết trong một tập (chỉ bản ghi có writer_id)."""
    counts = Counter(r["writer_id"] for r in records if r.get("writer_id"))
    total = sum(counts.values())
    return {w: round(c / total, 4) for w, c in sorted(counts.items())} if total else {}


def concentration_warnings(records: list[dict], max_share: float) -> list[str]:
    """Cảnh báo khi một người viết chiếm quá tỷ lệ `max_share` của tập. Ngưỡng do nhóm đặt."""
    warnings = []
    for writer, share in writer_shares(records).items():
        if share > max_share:
            warnings.append(f"{writer} chiếm {share:.1%} > {max_share:.1%}")
    return warnings


def writer_by_ticket(records: list[dict]) -> dict[str, str]:
    return {r["ticket_id"]: r["writer_id"] for r in records if r.get("writer_id")}
