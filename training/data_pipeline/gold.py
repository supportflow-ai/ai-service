"""Gold: kịch bản A (mặc định) và kịch bản B (ca đồng thuận, CHƯA BẬT).

- Kịch bản A (`gold_policy = "adjudicated_only"`): gold chỉ từ ca có phân xử.
- Kịch bản B (`gold_policy = "agreement_audited"`): gold cũng gồm ca đồng thuận, nhưng chỉ khi lô đã
  được kiểm mẫu chấp nhận. Chỉ bật khi nhóm xác nhận bằng cấu hình.
- Chưa chọn (`gold_policy` không đặt): không tạo gold, cổng ghi BLOCKED.

Quy trình kịch bản B:
1. `audit-agreement`: lấy mẫu ngẫu nhiên ca đồng thuận đủ điều kiện (tỷ lệ cấu hình được), ghi
   trạng thái lô (`audit_state.json`) và hàng đợi cho người làm chính.
2. Người làm chính xem từng ca: `confirm` (nhãn đúng) hoặc `overturn` (nhãn sai).
   Không được là người
   gán hay người viết của ca đó.
3. `promote-gold`: lô được chấp nhận khi mọi ca mẫu có `confirm`, không có `overturn`, và
   tập ứng viên
   không đổi từ lúc lấy mẫu. Khi đó mọi ca đồng thuận đủ điều kiện thành gold, kèm `audit_batch_id`.

Rà soát PII là điều kiện chung của mọi gold. Lệnh `pii-queue` xuất hàng đợi, người rà soát điền
`reviewed` hoặc `flagged`.
"""

from __future__ import annotations

import hashlib
import math

from pydantic import ValidationError

from training.data_pipeline.schema import (
    GOLD_ALLOWED_RESOLUTIONS,
    GOLD_RESOLUTIONS_AUDITED,
    TicketRecord,
)
from training.data_pipeline.store import read_csv

POLICIES: tuple[str, ...] = ("adjudicated_only", "agreement_audited")
REVIEW_DECISIONS: tuple[str, ...] = ("confirm", "overturn")
PII_DECISIONS: tuple[str, ...] = ("reviewed", "flagged")
EXCLUDING_FLAGS = frozenset({"needs-context", "skip"})
AUDIT_QUEUE_COLUMNS = [
    "ticket_id",
    "text_title",
    "text_description",
    "label_a_category",
    "label_a_impact",
    "label_a_urgency",
    "label_b_category",
    "label_b_impact",
    "label_b_urgency",
    "final_category",
    "final_impact",
    "final_urgency",
    "reviewer_id",
    "decision",
    "note",
]
PII_QUEUE_COLUMNS = [
    "ticket_id",
    "masked_text",
    "pii_review_status",
    "flags",
    "reviewer_id",
    "decision",
    "note",
]


def _rank(seed: int, key: str) -> str:
    return hashlib.sha256(f"{seed}|{key}".encode()).hexdigest()


def _fingerprint(ids: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(ids)).encode("utf-8")).hexdigest()


def policy_context(policy: str | None) -> dict:
    """Ngữ cảnh validation cho chính sách gold đã chọn."""
    if policy == "agreement_audited":
        return {"gold_resolutions": GOLD_RESOLUTIONS_AUDITED}
    return {"gold_resolutions": GOLD_ALLOWED_RESOLUTIONS}


def skip_reason(record: dict) -> str | None:
    """Điều kiện chung của mọi gold. Trả về lý do không đủ điều kiện, hoặc None."""
    if record.get("label_status") != "adjudicated":
        return "không ở trạng thái adjudicated"
    if record.get("source") not in {"real", "surveyed"}:
        return "nguồn không đủ điều kiện gold"
    if not record.get("category_label"):
        return "thiếu category"
    if record.get("pii_review_status") != "reviewed":
        return "chưa rà soát PII"
    if set(record.get("flags") or []) & EXCLUDING_FLAGS:
        return "có cờ needs-context hoặc skip"
    return None


def agreement_candidates(records: list[dict]) -> list[dict]:
    """Ca đồng thuận đủ điều kiện gold chung (chưa tính chính sách)."""
    return sorted(
        (r for r in records if r.get("resolution") == "agreement" and skip_reason(r) is None),
        key=lambda r: r["ticket_id"],
    )


def audit_state(records: list[dict], rate: float | None, seed: int) -> dict:
    """Lấy mẫu ngẫu nhiên có tái lập theo seed. Tỷ lệ phải được nhóm cấu hình."""
    if rate is None or not 0 < rate <= 1:
        raise ValueError("agreement_audit_rate phải nằm trong (0, 1] và do nhóm đặt")
    ids = [r["ticket_id"] for r in agreement_candidates(records)]
    count = math.ceil(rate * len(ids)) if ids else 0
    sample = sorted(sorted(ids, key=lambda t: _rank(seed, t))[:count])
    return {
        "rate": rate,
        "seed": seed,
        "candidate_ids": ids,
        "candidate_fingerprint": _fingerprint(ids),
        "sample_ids": sample,
    }


def audit_queue_rows(records: list[dict], state: dict) -> list[dict[str, str]]:
    """Hàng đợi cho người làm chính. Nhãn người gán và nhãn cuối đều hiện để đối chiếu."""
    by_id = {r["ticket_id"]: r for r in records}
    rows = []
    for ticket_id in state["sample_ids"]:
        record = by_id[ticket_id]
        a, b = record["label_a"], record["label_b"]
        rows.append(
            {
                "ticket_id": ticket_id,
                "text_title": record["text_title"],
                "text_description": record["text_description"],
                "label_a_category": a.get("category") or "",
                "label_a_impact": a.get("impact") or "",
                "label_a_urgency": a.get("urgency") or "",
                "label_b_category": b.get("category") or "",
                "label_b_impact": b.get("impact") or "",
                "label_b_urgency": b.get("urgency") or "",
                "final_category": record.get("category_label") or "",
                "final_impact": record.get("impact_label") or "",
                "final_urgency": record.get("urgency_label") or "",
                "reviewer_id": "",
                "decision": "",
                "note": "",
            }
        )
    return rows


def audit_decision(records: list[dict], state: dict, review_rows: list[dict[str, str]]) -> dict:
    """Quyết định chấp nhận lô. Chấp nhận khi đủ mẫu, không overturn, không lỗi, không lệch tập."""
    by_id = {r["ticket_id"]: r for r in records}
    current = _fingerprint([r["ticket_id"] for r in agreement_candidates(records)])
    stale = current != state["candidate_fingerprint"]
    sampled = set(state["sample_ids"])
    reviews: dict[str, str] = {}
    invalid: list[dict[str, str]] = []
    for row in review_rows:
        ticket_id = row["ticket_id"].strip()
        record = by_id.get(ticket_id)
        reviewer = row["reviewer_id"].strip()
        if ticket_id not in sampled:
            invalid.append({"ticket_id": ticket_id, "reason": "không thuộc mẫu kiểm"})
        elif row["decision"].strip() not in REVIEW_DECISIONS:
            invalid.append(
                {"ticket_id": ticket_id, "reason": "decision phải là confirm hoặc overturn"}
            )
        elif not reviewer:
            invalid.append({"ticket_id": ticket_id, "reason": "thiếu reviewer_id"})
        elif record and (
            reviewer in record.get("annotator_ids", []) or reviewer == record.get("writer_id")
        ):
            invalid.append(
                {"ticket_id": ticket_id, "reason": "người rà soát là người gán hoặc người viết"}
            )
        else:
            reviews[ticket_id] = row["decision"].strip()
    missing = sorted(sampled - set(reviews))
    overturned = sorted(t for t, d in reviews.items() if d == "overturn")
    accepted = not stale and bool(sampled) and not missing and not overturned and not invalid
    return {
        "accepted": accepted,
        "batch_id": f"AUD-{state['candidate_fingerprint'][:12]}" if accepted else None,
        "stale": stale,
        "candidate_ids": state["candidate_ids"],
        "rate": state["rate"],
        "candidates": len(state["candidate_ids"]),
        "sampled": len(sampled),
        "confirmed": sum(1 for d in reviews.values() if d == "confirm"),
        "overturned": overturned,
        "missing": missing,
        "invalid": invalid,
    }


def promote_gold(records: list[dict], *, policy: str | None, audit: dict | None) -> dict:
    """Gán gold cho ca đủ điều kiện theo chính sách đã chọn. Mỗi ca được kiểm lại bằng schema."""
    if policy not in POLICIES:
        raise ValueError("gold_policy chưa được nhóm chọn: adjudicated_only hoặc agreement_audited")
    audit_ok = policy == "agreement_audited" and audit is not None and audit["accepted"]
    audited_ids = set(audit["candidate_ids"]) if audit else set()
    out: list[dict] = []
    promoted: list[str] = []
    promoted_agreement = 0
    skipped: list[dict[str, str]] = []
    for record in records:
        ticket_id = record["ticket_id"]
        if record.get("label_status") != "adjudicated":
            out.append(record)
            continue
        reason = skip_reason(record)
        candidate = dict(record)
        if reason is None and record.get("resolution") == "adjudicated":
            candidate["label_status"] = "gold"
        elif reason is None and record.get("resolution") == "agreement":
            if policy != "agreement_audited":
                reason = "kịch bản adjudicated_only: ca đồng thuận không là gold"
            elif not audit_ok:
                reason = "lô kiểm mẫu chưa được chấp nhận"
            elif ticket_id not in audited_ids:
                reason = "ca không thuộc lô đã kiểm mẫu"
            else:
                candidate["label_status"] = "gold"
                candidate["audit_batch_id"] = audit["batch_id"]
        elif reason is None:
            reason = "resolution không hợp lệ"
        if reason is None:
            try:
                TicketRecord.model_validate(candidate, context=policy_context(policy))
            except ValidationError as exc:
                reason = f"không qua schema: {exc.errors()[0]['msg'][:120]}"
        if reason is None:
            promoted.append(ticket_id)
            promoted_agreement += candidate.get("resolution") == "agreement"
            out.append(candidate)
        else:
            skipped.append({"ticket_id": ticket_id, "reason": reason})
            out.append(record)
    return {
        "policy": policy,
        "promoted": len(promoted),
        "promoted_agreement": promoted_agreement,
        "promoted_ids": sorted(promoted),
        "skipped": skipped,
        "records": out,
    }


def pii_queue_rows(records: list[dict]) -> list[dict[str, str]]:
    """Ca chưa rà soát PII. Người rà soát đọc văn bản đã che và quyết định reviewed hoặc flagged."""
    return [
        {
            "ticket_id": r["ticket_id"],
            "masked_text": f"{r['text_title']} | {r['text_description']}",
            "pii_review_status": r["pii_review_status"],
            "flags": ";".join(r.get("flags") or []),
            "reviewer_id": "",
            "decision": "",
            "note": "",
        }
        for r in records
        if r.get("pii_review_status") != "reviewed"
    ]


def read_pii_review(path) -> tuple[dict[str, str], list[dict[str, str]]]:
    decisions: dict[str, str] = {}
    invalid: list[dict[str, str]] = []
    for row in read_csv(path):
        ticket_id = row["ticket_id"].strip()
        decision = row["decision"].strip()
        if decision not in PII_DECISIONS:
            invalid.append(
                {"ticket_id": ticket_id, "reason": "decision phải là reviewed hoặc flagged"}
            )
        elif not row["reviewer_id"].strip():
            invalid.append({"ticket_id": ticket_id, "reason": "thiếu reviewer_id"})
        else:
            decisions[ticket_id] = decision
    return decisions, invalid


def apply_pii_review(records: list[dict], decisions: dict[str, str]) -> list[dict]:
    out = []
    for record in records:
        updated = dict(record)
        if record["ticket_id"] in decisions:
            updated["pii_review_status"] = decisions[record["ticket_id"]]
        out.append(updated)
    return out
