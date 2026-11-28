"""Công cụ gán nhãn (prompt mục 8, g2). Mẫu theo lô, đọc nhãn, gộp hai người, hàng đợi phân xử,
kappa.

Quy tắc đã chốt:
- Mỗi người gán có file riêng, không thấy nhãn người khác. Mẫu không chứa nhãn từ bộ rule.
- Impact và Urgency chỉ nhận `High` hoặc để trống (g2 giữ nguyên, Low và Medium chưa duyệt).
- Category trống chỉ hợp lệ khi có cờ `needs-context`. Ca này và ca `skip` bị loại khỏi tập gộp.
- Hai người gán (A, B) phải là hai người khác nhau. Người phân xử (người làm chính) khác A, B và
  không phải người viết ticket.
- `resolution`: `agreement` khi A và B giống nhau trên mọi trục; `adjudicated` khi có bất đồng và
  người phân xử chốt. Lý do phân xử lưu trong `adjudication_reason`, tách khỏi `resolution`.
- Người gán trùng người viết cùng ticket: ghi vào `annotator_writer_conflict` và loại khỏi kappa.
- Lượt B/C không tạo `gold` cho ca `agreement` (quyết định của nhóm còn chờ).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from training.data_pipeline.schema import AXES, CATEGORY_CODES, Resolution, TicketRecord
from training.data_pipeline.store import read_csv

ANNOTATABLE_SOURCES = frozenset(
    {"real", "surveyed", "public_translated", "single_author_pilot"}
)
INFRA_VALUES = frozenset({"server", "network", "application", "endpoint", "none"})
ALLOWED_FLAGS = frozenset({"needs-context", "skip", "multi-intent"})
EXCLUDING_FLAGS = frozenset({"needs-context", "skip"})
ALLOWED_SEVERITY = frozenset({"", "High"})  # g2 giữ nguyên; Low và Medium chưa duyệt
ANNOTATION_COLUMNS = [
    "annotator_id",
    "sample_id",
    "text_title",
    "text_description",
    "category",
    "impact",
    "urgency",
    "infra_domain",
    "flags",
    "annotator_confidence",
    "evidence",
    "notes",
]
ADJUDICATION_COLUMNS = [
    "sample_id",
    "adjudicator_id",
    "category",
    "impact",
    "urgency",
    "adjudication_reason",
]
QUEUE_COLUMNS = [
    "sample_id",
    "disagreed_axes",
    "a_category",
    "a_impact",
    "a_urgency",
    "b_category",
    "b_impact",
    "b_urgency",
    "text_title",
    "text_description",
    "adjudicator_id",
    "category",
    "impact",
    "urgency",
    "adjudication_reason",
]


@dataclass(frozen=True)
class Annotation:
    annotator_id: str
    sample_id: str
    category: str  # "" nếu trống
    impact: str  # "" hoặc "High"
    urgency: str  # "" hoặc "High"
    infra_domain: str
    flags: tuple[str, ...]


def _flags(raw: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in raw.split(";") if part.strip())


def annotation_batches(
    records: list[dict], annotator_id: str, batch_size: int
) -> list[list[dict[str, str]]]:
    """Chia mẫu thành lô cho một người gán. Chỉ có văn bản đã che PII, không có nhãn nào."""
    if batch_size < 1:
        raise ValueError("batch_size phải ≥ 1")
    rows = [
        {
            "annotator_id": annotator_id,
            "sample_id": record["ticket_id"],
            "text_title": record["text_title"],
            "text_description": record["text_description"],
            "category": "",
            "impact": "",
            "urgency": "",
            "infra_domain": "",
            "flags": "",
            "annotator_confidence": "",
            "evidence": "",
            "notes": "",
        }
        for record in sorted(records, key=lambda r: r["ticket_id"])
        if record["source"] in ANNOTATABLE_SOURCES
    ]
    return [rows[i : i + batch_size] for i in range(0, len(rows), batch_size)]


def read_annotations(path: Path) -> tuple[dict[str, Annotation], list[dict[str, str]]]:
    """Đọc file của một người gán. Trả về (nhãn hợp lệ theo sample_id, lỗi theo dòng)."""
    annotations: dict[str, Annotation] = {}
    errors: list[dict[str, str]] = []
    for line, row in enumerate(read_csv(path), start=2):
        sample_id = row["sample_id"].strip()
        category = row["category"].strip()
        impact = row["impact"].strip()
        urgency = row["urgency"].strip()
        infra = row["infra_domain"].strip()
        flags = _flags(row["flags"])
        problems: list[str] = []
        if sample_id in annotations:
            problems.append("sample_id trùng trong cùng file")
        if category and category not in CATEGORY_CODES:
            problems.append(f"category {category!r} ngoài taxonomy")
        if not category and "needs-context" not in flags:
            problems.append("thiếu category và không có cờ needs-context")
        if impact not in ALLOWED_SEVERITY:
            problems.append(f"impact {impact!r}: chỉ nhận High hoặc để trống")
        if urgency not in ALLOWED_SEVERITY:
            problems.append(f"urgency {urgency!r}: chỉ nhận High hoặc để trống")
        if infra and infra not in INFRA_VALUES:
            problems.append(f"infra_domain {infra!r} không hợp lệ")
        unknown_flags = sorted(set(flags) - ALLOWED_FLAGS)
        if unknown_flags:
            problems.append(f"cờ không hợp lệ: {unknown_flags}")
        if problems:
            reason = "; ".join(problems)
            errors.append({"line": str(line), "sample_id": sample_id, "reason": reason})
            continue
        annotations[sample_id] = Annotation(
            annotator_id=row["annotator_id"].strip(),
            sample_id=sample_id,
            category=category,
            impact=impact,
            urgency=urgency,
            infra_domain=infra,
            flags=flags,
        )
    return annotations, errors


def read_adjudications(path: Path) -> tuple[dict[str, dict[str, str]], list[dict[str, str]]]:
    rows: dict[str, dict[str, str]] = {}
    errors: list[dict[str, str]] = []
    for line, row in enumerate(read_csv(path), start=2):
        sample_id = row["sample_id"].strip()
        problem = None
        if not row["adjudicator_id"].strip():
            problem = "thiếu adjudicator_id"
        elif row["impact"].strip() not in ALLOWED_SEVERITY or (
            row["urgency"].strip() not in ALLOWED_SEVERITY
        ):
            problem = "impact hoặc urgency ngoài High và trống"
        elif row["category"].strip() and row["category"].strip() not in CATEGORY_CODES:
            problem = "category ngoài taxonomy"
        if problem:
            errors.append({"line": str(line), "sample_id": sample_id, "reason": problem})
        else:
            rows[sample_id] = row
    return rows, errors


def merge_labels(
    records: list[dict],
    ann_a: dict[str, Annotation],
    ann_b: dict[str, Annotation],
    adjudications: dict[str, dict[str, str]],
) -> dict:
    """Gộp nhãn hai người. Trả về bản ghi đã kiểm, hàng đợi phân xử, ca loại, thiếu và lỗi."""
    merged: list[dict] = []
    queue: list[dict[str, str]] = []
    excluded: list[dict[str, str]] = []
    missing: list[str] = []
    invalid: list[dict[str, str]] = []
    stats: Counter[str] = Counter()

    for record in sorted(records, key=lambda r: r["ticket_id"]):
        sid = record["ticket_id"]
        if record["source"] not in ANNOTATABLE_SOURCES:
            continue
        a, b = ann_a.get(sid), ann_b.get(sid)
        if a is None or b is None:
            missing.append(sid)
            continue
        if a.annotator_id == b.annotator_id:
            invalid.append({"ticket_id": sid, "reason": "hai file gán cùng annotator_id"})
            continue
        flags = set(a.flags) | set(b.flags)
        if flags & EXCLUDING_FLAGS:
            reason = ",".join(sorted(flags & EXCLUDING_FLAGS))
            excluded.append({"ticket_id": sid, "reason": reason})
            continue

        writer = record.get("writer_id")
        conflicts = [x.annotator_id for x in (a, b) if writer and x.annotator_id == writer]
        if conflicts:
            stats["writer_conflict"] += 1

        label_a = {axis: getattr(a, axis) or None for axis in AXES}
        label_b = {axis: getattr(b, axis) or None for axis in AXES}
        disagreed = [axis for axis in AXES if label_a[axis] != label_b[axis]]
        final = {axis: label_a[axis] if axis not in disagreed else None for axis in AXES}
        reason = None
        resolution = Resolution.AGREEMENT

        if disagreed:
            adjudicator = adjudications.get(sid)
            if adjudicator is None:
                queue.append(_queue_row(sid, disagreed, a, b, record))
                stats["queue"] += 1
                continue
            who = adjudicator["adjudicator_id"].strip()
            if who in {a.annotator_id, b.annotator_id} or (writer and who == writer):
                invalid.append(
                    {"ticket_id": sid, "reason": "người phân xử trùng người gán hoặc người viết"}
                )
                continue
            reason = adjudicator["adjudication_reason"].strip()
            if not reason:
                invalid.append({"ticket_id": sid, "reason": "bất đồng nhưng thiếu lý do phân xử"})
                continue
            for axis in disagreed:
                final[axis] = adjudicator[axis].strip() or None
            resolution = Resolution.ADJUDICATED
            stats["adjudicated"] += 1
        else:
            stats["agreed"] += 1

        merged.append(
            _merged_record(
                record, a, b, label_a, label_b, final, reason, flags, resolution, conflicts
            )
        )

    checked: list[dict] = []
    for record in merged:
        try:
            TicketRecord.model_validate(record)
            checked.append(record)
        except ValueError as exc:
            invalid.append({"ticket_id": record["ticket_id"], "reason": str(exc)[:300]})
    return {
        "records": checked,
        "queue": queue,
        "excluded": excluded,
        "missing": missing,
        "invalid": invalid,
        "stats": dict(stats),
    }


def _queue_row(sid: str, disagreed: list[str], a: Annotation, b: Annotation, record: dict) -> dict:
    return {
        "sample_id": sid,
        "disagreed_axes": ";".join(disagreed),
        "a_category": a.category,
        "a_impact": a.impact,
        "a_urgency": a.urgency,
        "b_category": b.category,
        "b_impact": b.impact,
        "b_urgency": b.urgency,
        "text_title": record["text_title"],
        "text_description": record["text_description"],
        "adjudicator_id": "",
        "category": "",
        "impact": "",
        "urgency": "",
        "adjudication_reason": "",
    }


def _merged_record(
    record: dict,
    a: Annotation,
    b: Annotation,
    label_a: dict,
    label_b: dict,
    final: dict,
    reason: str | None,
    flags: set[str],
    resolution: Resolution,
    conflicts: list[str],
) -> dict:
    out = dict(record)
    out["label_a"] = label_a
    out["label_b"] = label_b
    out["annotator_ids"] = sorted({a.annotator_id, b.annotator_id})
    out["annotator_writer_conflict"] = sorted(conflicts)
    out["label_status"] = "adjudicated"
    out["resolution"] = resolution.value
    out["category_label"] = final["category"]
    out["impact_label"] = final["impact"]
    out["urgency_label"] = final["urgency"]
    out["adjudication_reason"] = reason
    out["guideline_versions"] = {
        "category": "CAT-2026-01",
        "impact": "SEV-2026-01",
        "urgency": "SEV-2026-01",
    }
    out["flags"] = sorted(flags)
    return out


def cohen_kappa(first: list[str], second: list[str]) -> float | None:
    """Cohen's kappa cho hai danh sách nhãn cùng độ dài. None khi không xác định (pe = 1)."""
    if len(first) != len(second):
        raise ValueError("Hai danh sách nhãn phải cùng độ dài")
    n = len(first)
    if n == 0:
        raise ValueError("Không có cặp nhãn nào")
    observed = sum(x == y for x, y in zip(first, second, strict=True)) / n
    count_a, count_b = Counter(first), Counter(second)
    labels = set(count_a) | set(count_b)
    expected = sum((count_a[label] / n) * (count_b[label] / n) for label in labels)
    if expected == 1:
        return None
    return (observed - expected) / (1 - expected)


def agreement_report(
    ann_a: dict[str, Annotation],
    ann_b: dict[str, Annotation],
    writer_of: dict[str, str] | None = None,
) -> dict:
    """Kappa theo trục trên mẫu có cả hai nhãn độc lập. Loại mẫu người gán trùng người viết.

    Không đặt ngưỡng ở đây. Ngưỡng do nhóm đặt trước khi gán chính thức
    (docs/data/labeling_guideline.md).
    """
    writer_of = writer_of or {}
    shared_all = sorted(set(ann_a) & set(ann_b))
    shared = [
        s
        for s in shared_all
        if writer_of.get(s) not in {ann_a[s].annotator_id, ann_b[s].annotator_id}
    ]
    report: dict[str, object] = {
        "paired_samples": len(shared),
        "excluded_writer_conflict": len(shared_all) - len(shared),
    }
    for axis in AXES:
        if not shared:
            report[axis] = {"n": 0, "kappa": None, "raw_agreement": None}
            continue
        first = [getattr(ann_a[s], axis) or "(trống)" for s in shared]
        second = [getattr(ann_b[s], axis) or "(trống)" for s in shared]
        raw = sum(x == y for x, y in zip(first, second, strict=True)) / len(shared)
        report[axis] = {
            "n": len(shared),
            "kappa": cohen_kappa(first, second),
            "raw_agreement": round(raw, 4),
        }
    return report
