"""Che thông tin cá nhân bằng quy tắc (g2 mục 5, prompt mục 7.2).

Chỉ bắt được dạng có cấu trúc: email, IPv4, số điện thoại, mã nhân viên, tên sau danh xưng.
- Chuỗi số có dấu chấm (2–4 phần) được xét như sau. Chỉ che `[IP]` khi đủ 4 phần, mỗi phần ≤ 255,
  và không đứng sau từ chỉ phiên bản (v, ver, version, build, phiên bản...).
  Mọi chuỗi còn lại giống số phiên bản (ví dụ 10.0.19045, 999.1.1.1, 2026.11.20, v1.2.3.4)
  không bị che, nhưng được đánh dấu `flagged` để rà soát.
- Tên không có danh xưng không được bắt; người rà soát phải kiểm tra (pii_review_status).
Số lần che được đếm theo từng lần thay thế, không đếm placeholder có sẵn trong dữ liệu gốc.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Chuỗi số có 2–4 phần, nối bằng dấu chấm, không dính chữ hay dấu chấm bên ngoài.
_DOTTED = re.compile(r"(?<![\w.])\d{1,6}(?:\.\d{1,6}){1,3}(?![\w.])")
_VERSION_TOKEN = re.compile(r"(?i)(?<![\w.])v\d+(?:\.\d+)+(?![\w.])")
_VERSION_CONTEXT = re.compile(
    r"(?i)(?:\bv|\bver|\bversion|\bbuild|\brelease|\bbản|\bphiên bản)\.?\s*$"
)
# Chuỗi số có dấu cách, chấm, gạch hoặc ngoặc. Lọc thêm theo số chữ số trong `_phone`.
_PHONE_CANDIDATE = re.compile(r"(?<![\w:/.-])\+?\(?\d[\d ()./-]{6,}\d(?![\w:/])")
_EMPLOYEE_ID = re.compile(r"\b(?:NV|EMP|MNV|STAFF)[-_ ]?\d{3,8}\b", re.IGNORECASE)
# Danh xưng, sau đó tối đa năm từ; chỉ che khi từ đầu viết hoa.
_NAME = re.compile(
    r"(?i:\b(?:anh|chị|ông|bà|bạn|mr|mrs|ms|dr|herr|frau|sr|sra|señor|senhor)\b)\.?\s+"
    r"((?:\S+\s*){1,5})"
)


@dataclass
class MaskResult:
    text: str
    counts: dict[str, int] = field(default_factory=dict)
    flagged: bool = False
    review_reasons: list[str] = field(default_factory=list)


def _phone_or_none(match: re.Match[str]) -> str | None:
    digits = sum(ch.isdigit() for ch in match.group(0))
    return "[PHONE]" if 9 <= digits <= 13 else None


def _name_or_none(match: re.Match[str]) -> str | None:
    """Che chuỗi từ viết hoa liền sau danh xưng. Giữ nguyên phần còn lại và khoảng trắng cuối."""
    captured = match.group(1)
    tokens = captured.split()
    take = 0
    while take < len(tokens) and tokens[take][:1].isupper():
        take += 1
    if take == 0:
        return None
    head = match.group(0)[: match.start(1) - match.start(0)]
    tail = " ".join(tokens[take:])
    trailing = captured[len(captured.rstrip()) :]
    return f"{head}[NAME]" + (f" {tail}" if tail else "") + trailing


def mask_pii(text: str) -> MaskResult:
    """Trả về văn bản đã che, số lần che theo loại, cờ cần rà soát và lý do rà soát."""
    counts: dict[str, int] = {}
    reasons: list[str] = []

    email_count = 0

    def email(_: re.Match[str]) -> str:
        nonlocal email_count
        email_count += 1
        return "[EMAIL]"

    text = _EMAIL.sub(email, text)
    counts["EMAIL"] = email_count

    version_like = len(_VERSION_TOKEN.findall(text))
    ip_count = 0

    def dotted(match: re.Match[str]) -> str:
        nonlocal ip_count, version_like
        parts = match.group(0).split(".")
        before = match.string[max(0, match.start() - 20) : match.start()]
        is_ip = (
            len(parts) == 4
            and all(int(part) <= 255 for part in parts)
            and not _VERSION_CONTEXT.search(before)
        )
        if is_ip:
            ip_count += 1
            return "[IP]"
        version_like += 1
        return match.group(0)

    text = _DOTTED.sub(dotted, text)
    counts["IP"] = ip_count
    if version_like:
        counts["VERSION_LIKE"] = version_like
        reasons.append("version_like_number")

    phones = 0

    def phone(match: re.Match[str]) -> str:
        nonlocal phones
        replaced = _phone_or_none(match)
        if replaced is None:
            return match.group(0)
        phones += 1
        return replaced

    text = _PHONE_CANDIDATE.sub(phone, text)
    counts["PHONE"] = phones

    text, n = _EMPLOYEE_ID.subn("[ID]", text)
    counts["ID"] = n

    names = 0

    def name(match: re.Match[str]) -> str:
        nonlocal names
        replaced = _name_or_none(match)
        if replaced is None:
            return match.group(0)
        names += 1
        return replaced

    text = _NAME.sub(name, text)
    counts["NAME"] = names
    if names:
        reasons.append("name_heuristic")

    return MaskResult(
        text=text,
        counts={k: v for k, v in counts.items() if v},
        flagged=bool(names or version_like),
        review_reasons=reasons,
    )
