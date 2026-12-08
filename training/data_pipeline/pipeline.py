"""Pipeline: nhập → kiểm → khử trùng lặp → gộp nhãn → biến thể → gold → chia tập → cổng → đóng băng.

Phần tự động. Các bước cần người (dịch, gán nhãn, phân xử, rà PII, kiểm mẫu ca đồng thuận)
có lệnh riêng trong `__main__`. Mọi bản ghi bị loại đều có lý do và được ghi vào báo cáo.
"""

from __future__ import annotations

import csv
import json
import tomllib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from training.data_pipeline.dedup import Item, deduplicate
from training.data_pipeline.gold import (
    POLICIES,
    apply_pii_review,
    audit_decision,
    audit_queue_rows,
    audit_state,
    pii_queue_rows,
    promote_gold,
    read_pii_review,
)
from training.data_pipeline.quality import GateConfig, render_markdown, run_gate, write_dataset
from training.data_pipeline.schema import CATEGORY_CODES, TicketRecord, review_warnings
from training.data_pipeline.sources import (
    TASKSOURCE_DOI,
    TASKSOURCE_LICENSE,
    TASKSOURCE_REVISION,
    import_translations,
    import_writer_submissions,
)
from training.data_pipeline.split import assign_splits, default_quotas
from training.data_pipeline.store import read_csv, read_jsonl, write_csv, write_jsonl
from training.data_pipeline.synthetic import (
    VARIANT_KINDS,
    drop_variants_of_evaluation_parents,
    make_variants,
)

TAXONOMY_VERSION = "contract-v1: 11 mã Category, Impact và Urgency Low/Medium/High"
PII_QUEUE_COLUMNS = [
    "ticket_id",
    "masked_text",
    "pii_review_status",
    "flags",
    "reviewer_id",
    "decision",
    "note",
]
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


@dataclass(frozen=True)
class PipelineConfig:
    work_dir: Path
    translations_checked: Path | None
    writer_submissions: Path | None
    scenario_cards: Path | None
    dedup_threshold: float
    synthetic_seed: int
    synthetic_kinds: tuple[str, ...]
    split_seed: int = 20261120
    gate: GateConfig = field(default_factory=GateConfig)


def load_config(path: Path) -> PipelineConfig:
    """Đọc TOML. Đường dẫn tương đối được tính từ thư mục chứa file cấu hình."""
    base = path.parent
    data = tomllib.loads(path.read_text(encoding="utf-8"))

    def optional(key: str) -> Path | None:
        value = data["paths"].get(key)
        return (base / value).resolve() if value else None

    params = data.get("params", {})
    gates = data.get("gates", {})
    policy = gates.get("gold_policy")
    if policy is not None and policy not in POLICIES:
        raise ValueError(f"gold_policy phải là một trong {POLICIES} hoặc để trống")
    calibration = gates.get("calibration_quota_per_category")
    gate = GateConfig(
        writer_share_max=gates.get("writer_share_max"),
        kappa_min={
            "category": gates.get("kappa_min_category"),
            "impact": gates.get("kappa_min_impact"),
            "urgency": gates.get("kappa_min_urgency"),
        },
        calibration_quota=int(calibration) if calibration is not None else None,
        gold_policy=policy,
        agreement_audit_rate=gates.get("agreement_audit_rate"),
    )
    return PipelineConfig(
        work_dir=(base / data["paths"]["work_dir"]).resolve(),
        translations_checked=optional("translations_checked"),
        writer_submissions=optional("writer_submissions"),
        scenario_cards=optional("scenario_cards"),
        dedup_threshold=float(params.get("dedup_threshold", 0.95)),
        synthetic_seed=int(params.get("synthetic_seed", 20261120)),
        synthetic_kinds=tuple(params.get("synthetic_kinds", VARIANT_KINDS)),
        split_seed=int(params.get("split_seed", 20261120)),
        gate=gate,
    )


def _validated(records: list[dict]) -> tuple[list[dict], list[dict[str, str]]]:
    valid: list[dict] = []
    rejected: list[dict[str, str]] = []
    for record in records:
        try:
            TicketRecord.model_validate(record)
            valid.append(record)
        except ValueError as exc:
            rejected.append({"ticket_id": str(record.get("ticket_id")), "reason": str(exc)[:300]})
    return valid, rejected


def build_curated(records: list[dict], *, dedup_threshold: float) -> dict:
    """Kiểm schema, khử trùng lặp, gắn nhóm gần trùng. Thuần, không I/O."""
    valid, rejected = _validated(records)
    dedup = deduplicate(
        [Item(r["ticket_id"], r["text_normalized"]) for r in valid], threshold=dedup_threshold
    )
    removed_ids = {item["ticket_id"] for item in dedup.removed}
    kept: list[dict] = []
    for record in valid:
        tid = record["ticket_id"]
        if tid in removed_ids:
            continue
        group = dedup.group_of.get(tid, tid)
        if group != tid:
            record["split_group_id"] = group
        kept.append(record)

    warnings: dict[str, list[str]] = {}
    for record in kept:
        found = review_warnings(TicketRecord.model_validate(record))
        if found:
            warnings[record["ticket_id"]] = list(found)
    return {
        "records": kept,
        "rejected": rejected,
        "dedup_removed": dedup.removed,
        "near_duplicate_pairs": dedup.near_duplicate_pairs,
        "warnings": warnings,
    }


def build_variants(records: list[dict], *, seed: int, kinds: tuple[str, ...]) -> dict:
    """Biến thể từ bản đã gộp nhãn. Trả về các biến thể (chỉ synthetic), bỏ qua, từ chối, loại."""
    variants: list[dict] = []
    skipped: list[dict[str, str]] = []
    for record in records:
        made, miss = make_variants(record, kinds, seed)
        variants.extend(made)
        skipped.extend(miss)
    valid, rejected = _validated(variants)
    kept, dropped = drop_variants_of_evaluation_parents(records + valid)
    return {
        "records": [r for r in kept if r["source"] == "synthetic"],
        "skipped": skipped,
        "rejected": rejected,
        "dropped": dropped,
    }


def _stats(records: list[dict]) -> dict:
    return {
        "records": len(records),
        "by_source": dict(Counter(r["source"] for r in records)),
        "by_label_status": dict(Counter(r["label_status"] for r in records)),
        "by_split": dict(Counter(r["split"] for r in records)),
        "by_category": dict(Counter(r.get("category_label") or "(trống)" for r in records)),
        "by_impact": dict(Counter(r.get("impact_label") or "(trống)" for r in records)),
        "by_urgency": dict(Counter(r.get("urgency_label") or "(trống)" for r in records)),
        "pii_review_status": dict(Counter(r["pii_review_status"] for r in records)),
    }


def _write_report(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def _labels_dir(config: PipelineConfig) -> Path:
    return config.work_dir / "processed" / "labels"


def run(config: PipelineConfig, *, at: str) -> dict:
    """Chạy phần tự động đến bản chuẩn. Ghi `processed/curated.jsonl`. `at` là thời điểm nhập."""
    records: list[dict] = []
    import_report: dict[str, object] = {}
    if config.translations_checked and config.translations_checked.is_file():
        translated, rejected = import_translations(config.translations_checked, at)
        records.extend(translated)
        import_report["translations"] = {"imported": len(translated), "rejected": rejected}
    if config.writer_submissions and config.scenario_cards and config.writer_submissions.is_file():
        submitted, rejected = import_writer_submissions(
            config.writer_submissions, config.scenario_cards, at
        )
        records.extend(submitted)
        import_report["writer_submissions"] = {"imported": len(submitted), "rejected": rejected}

    result = build_curated(records, dedup_threshold=config.dedup_threshold)
    out = config.work_dir / "processed"
    write_jsonl(result["records"], out / "curated.jsonl")
    report = {
        "run_at": at,
        "import": import_report,
        "rejected": result["rejected"],
        "dedup": {
            "removed": result["dedup_removed"],
            "near_duplicate_pairs": result["near_duplicate_pairs"],
            "threshold": config.dedup_threshold,
        },
        "warnings": result["warnings"],
        "stats": _stats(result["records"]),
    }
    _write_report(out / "pipeline_report.json", report)
    return report


def run_variants(config: PipelineConfig, adjudicated: Path) -> dict:
    """Sinh biến thể từ `adjudicated.jsonl` (sau merge-labels). Ghi `processed/synthetic.jsonl`."""
    result = build_variants(
        read_jsonl(adjudicated), seed=config.synthetic_seed, kinds=config.synthetic_kinds
    )
    out = config.work_dir / "processed"
    write_jsonl(result["records"], out / "synthetic.jsonl")
    report = {
        "seed": config.synthetic_seed,
        "kinds": list(config.synthetic_kinds),
        "variants": len(result["records"]),
        "skipped": result["skipped"],
        "rejected": result["rejected"],
        "dropped": result["dropped"],
        "stats": _stats(result["records"]),
    }
    _write_report(out / "synthetic_report.json", report)
    return report


def _adjudicated_with_pii(config: PipelineConfig) -> list[dict]:
    """Ca đã gộp nhãn, áp quyết định rà soát PII nếu có (labels/pii_review.csv)."""
    labels = _labels_dir(config)
    adjudicated = labels / "adjudicated.jsonl"
    if not adjudicated.is_file():
        raise RuntimeError("Chưa có ca đã gộp nhãn: chạy merge-labels trước.")
    records = read_jsonl(adjudicated)
    review = labels / "pii_review.csv"
    if review.is_file():
        decisions, _ = read_pii_review(review)
        records = apply_pii_review(records, decisions)
    return records


def run_pii_queue(config: PipelineConfig) -> dict:
    """Hàng đợi rà soát PII cho các ca đã gộp nhãn (labels/pii_queue.csv)."""
    rows = pii_queue_rows(read_jsonl(_labels_dir(config) / "adjudicated.jsonl"))
    path = _labels_dir(config) / "pii_queue.csv"
    write_csv(rows, path, PII_QUEUE_COLUMNS)
    return {"queue": len(rows), "path": str(path)}


def run_audit(config: PipelineConfig) -> dict:
    """Kịch bản B: lấy mẫu ca đồng thuận để người làm chính kiểm (chỉ khi chọn B)."""
    if config.gate.gold_policy != "agreement_audited":
        raise RuntimeError("Kiểm mẫu ca đồng thuận chỉ dùng khi gold_policy = agreement_audited.")
    labels = _labels_dir(config)
    records = _adjudicated_with_pii(config)
    state = audit_state(records, config.gate.agreement_audit_rate, config.split_seed)
    _write_report(labels / "audit_state.json", state)
    write_csv(audit_queue_rows(records, state), labels / "audit_queue.csv", AUDIT_QUEUE_COLUMNS)
    return {
        "rate": state["rate"],
        "candidates": len(state["candidate_ids"]),
        "sampled": len(state["sample_ids"]),
        "fingerprint": state["candidate_fingerprint"],
    }


def run_promote(config: PipelineConfig, *, audit_review: Path | None) -> dict:
    """Gán gold theo chính sách đã chọn. Ghi `labels/gold_stage.jsonl` và báo cáo kèm theo."""
    policy = config.gate.gold_policy
    if policy not in POLICIES:
        raise ValueError("gold_policy chưa được nhóm chọn: adjudicated_only hoặc agreement_audited")
    labels = _labels_dir(config)
    records = _adjudicated_with_pii(config)
    audit = None
    if policy == "agreement_audited":
        state_path = labels / "audit_state.json"
        if not state_path.is_file():
            raise RuntimeError("Chưa có lượt kiểm mẫu: chạy audit-agreement trước.")
        state = json.loads(state_path.read_text(encoding="utf-8"))
        reviews = read_csv(audit_review) if audit_review and audit_review.is_file() else []
        audit = audit_decision(records, state, reviews)
    _write_report(
        labels / "audit_decision.json", audit or {"not_applicable": True, "accepted": False}
    )
    result = promote_gold(records, policy=policy, audit=audit)
    write_jsonl(result["records"], labels / "gold_stage.jsonl")
    report = {
        "policy": policy,
        "promoted": result["promoted"],
        "promoted_agreement": result["promoted_agreement"],
        "skipped": result["skipped"],
        "audit": audit,
    }
    _write_report(labels / "promotion_report.json", report)
    return report


def load_card_maps(cards: Path | None) -> tuple[dict[str, str], dict[str, str]]:
    """(card_id -> Category dự kiến, card_id -> variation_focus)."""
    if cards is None or not cards.is_file():
        return {}, {}
    with cards.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    return (
        {r["card_id"]: r["category_expected"] for r in rows},
        {r["card_id"]: r["variation_focus"] for r in rows},
    )


def load_pool(processed: Path) -> list[dict]:
    """Gộp bản ghi theo thứ tự ghi đè: curated, ca đã gộp nhãn, rồi synthetic."""
    labels = processed / "labels"
    labelled = labels / "gold_stage.jsonl"
    if not labelled.is_file():
        labelled = labels / "adjudicated.jsonl"
    pool: dict[str, dict] = {}
    for path in (processed / "curated.jsonl", labelled, processed / "synthetic.jsonl"):
        if path.is_file():
            for record in read_jsonl(path):
                pool[record["ticket_id"]] = record
    return list(pool.values())


def _quotas(config: PipelineConfig) -> dict[str, dict[str, int]]:
    quotas = default_quotas(CATEGORY_CODES)
    if config.gate.calibration_quota is not None:
        quotas["calibration"] = {c: config.gate.calibration_quota for c in CATEGORY_CODES}
    return quotas


def run_split(config: PipelineConfig, *, gate_report: Path | None, report_md: Path | None) -> dict:
    """Chia tập theo nhóm, kiểm tái lập, chạy cổng. Ghi `processed/splits/`. Không đóng băng."""
    processed = config.work_dir / "processed"
    splits_dir = processed / "splits"
    records = load_pool(processed)
    _, card_focus = load_card_maps(config.scenario_cards)
    quotas = _quotas(config)

    first = assign_splits(records, seed=config.split_seed, card_focus=card_focus, quotas=quotas)
    again = assign_splits(records, seed=config.split_seed, card_focus=card_focus, quotas=quotas)
    kappa_path = _labels_dir(config) / "agreement.json"
    kappa = json.loads(kappa_path.read_text(encoding="utf-8")) if kappa_path.is_file() else None
    audit_path = _labels_dir(config) / "audit_decision.json"
    audit = json.loads(audit_path.read_text(encoding="utf-8")) if audit_path.is_file() else None
    if audit is not None and audit.get("not_applicable"):
        audit = None

    _write_report(
        splits_dir / "assignment_report.json",
        {
            "seed": config.split_seed,
            "fingerprint": first["fingerprint"],
            "dropped": first["dropped"],
            "unlabelled": first["unlabelled"],
            "shortage": first["shortage"],
            "challenge_shortage": first["challenge_shortage"],
            "quotas": quotas,
        },
    )
    _write_report(splits_dir / "assignment.json", first["assignment"])
    gate = run_gate(
        records,
        first["assignment"],
        config.gate,
        card_focus=card_focus,
        fingerprint_again=again["fingerprint"],
        kappa_report=kappa,
        manifest_dir=config.work_dir / "v1",
        audit=audit,
    )
    _write_report(gate_report or splits_dir / "gate.json", gate)
    if report_md is not None:
        report_md.parent.mkdir(parents=True, exist_ok=True)
        report_md.write_text(
            render_markdown(gate, "Báo cáo chất lượng dữ liệu v1"), encoding="utf-8"
        )
    return {"overall": gate["overall"], "gate": gate, "assignment": first}


def freeze_dataset(config: PipelineConfig) -> dict:
    """Đóng băng v1 vào `data/v1/` với MANIFEST.json. Từ chối nếu gate chưa PASS."""
    processed = config.work_dir / "processed"
    gate_path = processed / "splits" / "gate.json"
    if not gate_path.is_file():
        raise RuntimeError("Chưa có gate. Chạy `split` trước.")
    gate = json.loads(gate_path.read_text(encoding="utf-8"))
    if gate["overall"] != "PASS":
        raise RuntimeError(f"Không đóng băng: quality gate là {gate['overall']}.")
    assignment = json.loads((processed / "splits" / "assignment.json").read_text(encoding="utf-8"))
    records = load_pool(processed)
    split_records = [
        dict(r, split=assignment[r["ticket_id"]]) for r in records if r["ticket_id"] in assignment
    ]
    consent = Counter(r["provenance"]["consent"] for r in split_records)
    audit_path = _labels_dir(config) / "audit_decision.json"
    audit = json.loads(audit_path.read_text(encoding="utf-8")) if audit_path.is_file() else {}
    meta = {
        "data_version": "v1",
        "taxonomy_version": TAXONOMY_VERSION,
        "guideline_version": {
            "category": "CAT-2026-01",
            "impact": "SEV-2026-01",
            "urgency": "SEV-2026-01",
        },
        "sources": [
            {
                "name": "tasksource/it-support-tickets",
                "revision": TASKSOURCE_REVISION,
                "license": TASKSOURCE_LICENSE,
                "doi": TASKSOURCE_DOI,
            }
        ],
        "consent_summary": dict(consent),
        "preprocessing_version": "1",
        "split_seed": config.split_seed,
        "gold_policy": config.gate.gold_policy,
        "agreement_audit": {k: audit.get(k) for k in ("batch_id", "rate", "sampled", "accepted")}
        if audit and not audit.get("not_applicable")
        else None,
        "gate_config": {
            "writer_share_max": config.gate.writer_share_max,
            "kappa_min": config.gate.kappa_min,
            "min_per_category": config.gate.min_per_category,
            "calibration_quota": config.gate.calibration_quota,
        },
    }
    return write_dataset(split_records, config.work_dir / "v1", manifest_meta=meta, gate=gate)
