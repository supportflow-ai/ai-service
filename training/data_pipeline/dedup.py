"""Khử trùng lặp (prompt mục 7.4).

- Trùng chính xác (sau chuẩn hóa): chỉ giữ một bản, các bản còn lại bị loại và ghi lý do cùng ID
  bản được giữ. Không loại âm thầm.
- Gần trùng: TF-IDF trên 3-gram ký tự, cosine ≥ ngưỡng (tham khảo 0,95). Các bản trong cùng cụm
  được gắn cùng `group_of` (dùng làm split_group_id) và đưa vào danh sách rà soát. Không tự loại.
Cụm được nối bắc cầu (union-find), nên A≈B và B≈C thì A, B, C cùng một nhóm.
`cross_near_duplicates` dùng để kiểm trùng giữa hai tập (lượt C).
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

NEAR_DUP_THRESHOLD = 0.95  # tham khảo prompt mục 7.4; cấu hình được qua pipeline


@dataclass(frozen=True)
class Item:
    ticket_id: str
    normalized: str


@dataclass
class DedupResult:
    kept: list[Item]
    removed: list[dict[str, str]]  # ticket_id, reason, kept_ticket_id
    group_of: dict[str, str]  # ticket_id (bản giữ lại) -> nhóm
    near_duplicate_pairs: list[dict[str, object]]  # để rà soát


def _grams(text: str, n: int = 3) -> Counter[str]:
    return Counter(text[i : i + n] for i in range(max(len(text) - n + 1, 1)))


def _vectors(items: list[Item], corpus: list[Item] | None = None) -> list[dict[str, float]]:
    """Vector TF-IDF đã chuẩn hóa L2. IDF tính trên `corpus` (mặc định chính `items`)."""
    base = corpus if corpus is not None else items
    document_freq: Counter[str] = Counter()
    for item in base:
        document_freq.update(_grams(item.normalized).keys())
    total = len(base)
    vectors: list[dict[str, float]] = []
    for item in items:
        counts = _grams(item.normalized)
        weights = {
            gram: (1 + math.log(tf)) * (math.log((1 + total) / (1 + document_freq[gram])) + 1)
            for gram, tf in counts.items()
        }
        norm = math.sqrt(sum(w * w for w in weights.values())) or 1.0
        vectors.append({gram: w / norm for gram, w in weights.items()})
    return vectors


def _cosine(u: dict[str, float], v: dict[str, float]) -> float:
    if len(u) > len(v):
        u, v = v, u
    return sum(weight * v.get(gram, 0.0) for gram, weight in u.items())


def deduplicate(items: list[Item], threshold: float = NEAR_DUP_THRESHOLD) -> DedupResult:
    ordered = sorted(items, key=lambda item: item.ticket_id)
    first_by_text: dict[str, str] = {}
    kept: list[Item] = []
    removed: list[dict[str, str]] = []
    for item in ordered:
        if item.normalized in first_by_text:
            removed.append(
                {
                    "ticket_id": item.ticket_id,
                    "reason": "exact_duplicate",
                    "kept_ticket_id": first_by_text[item.normalized],
                }
            )
        else:
            first_by_text[item.normalized] = item.ticket_id
            kept.append(item)

    vectors = _vectors(kept)
    parent = list(range(len(kept)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    pairs: list[tuple[int, int, float]] = []
    for i in range(len(kept)):
        for j in range(i + 1, len(kept)):
            similarity = _cosine(vectors[i], vectors[j])
            if similarity >= threshold:
                pairs.append((i, j, similarity))
                parent[find(i)] = find(j)

    members: dict[int, list[str]] = {}
    for index, item in enumerate(kept):
        members.setdefault(find(index), []).append(item.ticket_id)
    group_of: dict[str, str] = {}
    for ids in members.values():
        if len(ids) == 1:
            group_of[ids[0]] = ids[0]
        else:
            group_key = f"NG-{min(ids)}"
            for ticket_id in ids:
                group_of[ticket_id] = group_key

    near = [
        {
            "a": kept[i].ticket_id,
            "b": kept[j].ticket_id,
            "similarity": round(similarity, 4),
        }
        for i, j, similarity in pairs
    ]
    return DedupResult(kept=kept, removed=removed, group_of=group_of, near_duplicate_pairs=near)


def cross_near_duplicates(
    left: list[Item], right: list[Item], threshold: float = NEAR_DUP_THRESHOLD
) -> list[dict[str, object]]:
    """Cặp (a thuộc left, b thuộc right) có cosine ≥ threshold. Dùng để kiểm trùng giữa hai tập."""
    if not left or not right:
        return []
    corpus = left + right
    vectors_left = _vectors(left, corpus)
    vectors_right = _vectors(right, corpus)
    pairs = []
    for i, u in enumerate(vectors_left):
        for j, v in enumerate(vectors_right):
            similarity = _cosine(u, v)
            if similarity >= threshold:
                pairs.append(
                    {
                        "left": left[i].ticket_id,
                        "right": right[j].ticket_id,
                        "similarity": round(similarity, 4),
                    }
                )
    return pairs
