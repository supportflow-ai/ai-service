"""Biến thể tổng hợp cho tập huấn luyện (prompt mục 6.3). Không dùng LLM.

Mỗi biến thể có `parent_id`, kế thừa `split_group_id` và nhãn của bản gốc, và luôn ở split train.
Nếu bản gốc thuộc tập đánh giá thì mọi biến thể của nó bị loại
(drop_variants_of_evaluation_parents).
Biến thể được tạo từ văn bản đã che PII, nên không chứa thông tin cá nhân mới.
"""

from __future__ import annotations

import random
import re

from supportflow_ai.adapters.classifiers.ml.text import (
    PREPROCESSING_VERSION,
    compose_input,
    strip_diacritics,
)
from training.data_pipeline.preprocess import MAX_CHARS
from training.data_pipeline.store import sha256_text

VARIANT_KINDS: tuple[str, ...] = ("no_diacritics", "abbreviation", "typo", "english_term")
EVALUATION_SPLITS = frozenset({"validation", "calibration", "test", "challenge"})
DERIVABLE_SOURCES = frozenset({"real", "surveyed", "public_translated"})

ABBREVIATIONS: dict[str, str] = {
    "không": "k",
    "được": "đc",
    "đang": "đg",
    "khách hàng": "kh",
    "điện thoại": "đt",
    "ứng dụng": "app",
}
ENGLISH_TERMS: dict[str, str] = {
    "mật khẩu": "password",
    "tài khoản": "account",
    "máy in": "printer",
    "phần mềm": "software",
    "thư điện tử": "email",
    "kết nối mạng": "network connection",
    "ổ cứng": "hard disk",
    "đăng nhập": "login",
}


def _replace_terms(text: str, table: dict[str, str]) -> str:
    for source, target in table.items():
        text = re.sub(r"(?<!\w)" + re.escape(source) + r"(?!\w)", target, text, flags=re.IGNORECASE)
    return text


def _typo(text: str, rng: random.Random) -> str:
    """Hoán đổi hai ký tự liền kề trong một từ đủ dài. Vị trí do seed quyết định."""
    words = text.split(" ")
    candidates = [i for i, w in enumerate(words) if len(w) >= 4]
    if not candidates:
        return text
    index = rng.choice(candidates)
    word = words[index]
    pos = rng.randrange(1, len(word) - 2)
    words[index] = word[:pos] + word[pos + 1] + word[pos] + word[pos + 2 :]
    return " ".join(words)


def _transform(text: str, kind: str, rng: random.Random) -> str:
    if kind == "no_diacritics":
        return strip_diacritics(text)
    if kind == "abbreviation":
        return _replace_terms(text, ABBREVIATIONS)
    if kind == "typo":
        return _typo(text, rng)
    if kind == "english_term":
        return _replace_terms(text, ENGLISH_TERMS)
    raise ValueError(f"Loại biến thể không hỗ trợ: {kind}")


def make_variants(
    parent: dict, kinds: tuple[str, ...] = VARIANT_KINDS, seed: int = 20261120
) -> tuple[list[dict], list[dict[str, str]]]:
    """Tạo biến thể từ một bản gốc. Trả về (biến thể, các lần bỏ qua kèm lý do)."""
    skipped: list[dict[str, str]] = []
    if parent["source"] not in DERIVABLE_SOURCES:
        return [], [{"parent": parent["ticket_id"], "reason": "nguồn cha không được tổng hợp"}]
    if parent["split"] != "train":
        return [], [{"parent": parent["ticket_id"], "reason": "cha không ở train"}]
    if parent.get("category_label") is None:
        return [], [{"parent": parent["ticket_id"], "reason": "cha chưa có nhãn để kế thừa"}]

    variants: list[dict] = []
    for kind in kinds:
        rng = random.Random(f"{seed}|{parent['ticket_id']}|{kind}")
        title = _transform(parent["text_title"], kind, rng)
        description = _transform(parent["text_description"], kind, rng)
        if (title, description) == (parent["text_title"], parent["text_description"]):
            skipped.append({"parent": parent["ticket_id"], "reason": f"{kind} không đổi văn bản"})
            continue
        variants.append(
            {
                "ticket_id": f"SY-{parent['ticket_id']}-{kind}",
                "created_at": parent["created_at"],
                "source": "synthetic",
                "parent_id": parent["ticket_id"],
                "text_title": title,
                "text_description": description,
                "text_normalized": compose_input(title, description, max_chars=MAX_CHARS),
                "category_label": parent["category_label"],
                "impact_label": parent.get("impact_label"),
                "urgency_label": parent.get("urgency_label"),
                "label_status": "draft",
                "guideline_version": parent["guideline_version"],
                "provenance": {
                    "license": f"tổng hợp từ {parent['ticket_id']}; kế thừa giấy phép của cha",
                    "consent": parent["provenance"]["consent"],
                    "source_revision": f"synthetic-{kind}-v1",
                    "checksum": sha256_text(title + "\n" + description),
                },
                "split_group_id": parent["split_group_id"],
                "split": "train",
                "pii_review_status": parent.get("pii_review_status", "pending"),
                "preprocessing_version": PREPROCESSING_VERSION,
            }
        )
    return variants, skipped


def drop_variants_of_evaluation_parents(
    records: list[dict],
) -> tuple[list[dict], list[dict[str, str]]]:
    """Loại mọi biến thể có cha thuộc tập đánh giá (prompt mục 6.3). Trả về (giữ lại, đã loại)."""
    eval_parents = {
        r["ticket_id"]
        for r in records
        if r["split"] in EVALUATION_SPLITS and r["source"] != "synthetic"
    }
    kept: list[dict] = []
    dropped: list[dict[str, str]] = []
    for record in records:
        if record["source"] == "synthetic" and record["parent_id"] in eval_parents:
            dropped.append({"ticket_id": record["ticket_id"], "reason": "cha thuộc tập đánh giá"})
        else:
            kept.append(record)
    return kept, dropped
