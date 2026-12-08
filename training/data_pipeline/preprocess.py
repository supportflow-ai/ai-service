"""Kiểm tra đầu vào, làm sạch, che PII và chuẩn hóa văn bản (prompt mục 7.1 và 7.2).

Thứ tự: Validate → Mask PII → Normalize. Bản lưu giữ dấu tiếng Việt. Bản chuẩn hóa
dùng `ml/text.normalize`, cùng hàm với suy luận, để không lệch tiền xử lý.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from supportflow_ai.adapters.classifiers.ml.text import normalize
from training.data_pipeline.pii import mask_pii

MAX_CHARS = 4000
TITLE_MAX_CHARS = 120

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SPACE = re.compile(r"\s+")
_SENTENCE_END = re.compile(r"[.!?]")


@dataclass(frozen=True)
class Prepared:
    text: str  # NFC, đã che PII, không ký tự điều khiển, giữ dấu
    normalized: str  # qua ml.text.normalize
    pii_counts: dict[str, int]
    pii_flagged: bool


def clean_text(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = _CONTROL.sub("", text)
    return _SPACE.sub(" ", text).strip()


def reject_reason(text: str) -> str | None:
    """Lý do từ chối đầu vào thô, hoặc None nếu hợp lệ. Dùng để ghi báo cáo, không loại âm thầm."""
    cleaned = clean_text(text)
    if not cleaned:
        return "rỗng sau khi làm sạch"
    if len(cleaned) > MAX_CHARS:
        return f"vượt {MAX_CHARS} ký tự"
    return None


def prepare(text: str) -> Prepared:
    masked = mask_pii(clean_text(text))
    return Prepared(
        text=masked.text,
        normalized=normalize(masked.text),
        pii_counts=masked.counts,
        pii_flagged=masked.flagged,
    )


def derive_title(description: str) -> str:
    """Tiêu đề lấy từ câu đầu, dùng khi nguồn chỉ có một trường văn bản (tasksource)."""
    first = _SENTENCE_END.split(description, maxsplit=1)[0].strip() or description
    return first[:TITLE_MAX_CHARS].strip()
