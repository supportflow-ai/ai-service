"""Quality gate, đóng băng và manifest (prompt mục 10, 11).

Trạng thái mỗi kiểm tra: PASS, FAIL (lỗi thật), hoặc BLOCKED (thiếu dữ liệu hoặc quyết định của
nhóm).
Không đặt PASS khi chưa có bằng chứng thực thi. Thiếu hụt ghi kèm số liệu.
Kết quả tổng: PASS khi mọi kiểm tra (trừ manifest, kiểm sau khi đóng băng) PASS; FAIL khi có FAIL;
ngược lại BLOCKED.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from training.data_pipeline.dedup import Item, cross_near_duplicates
from training.data_pipeline.schema import CATEGORY_CODES, TicketRecord
from training.data_pipeline.split import (
    CHALLENGE_GROUPS,
    CHALLENGE_TARGET,
    EVAL_SPLITS,
    FOCUS_TO_CHALLENGE,
    TARGETS,
    split_fingerprint,
)
from training.data_pipeline.store import sha256_file, write_csv, write_jsonl
from training.data_pipeline.writers import concentration_warnings

SPLITS = ("train", "validation", "calibration", "test", "challenge")
PASS, FAIL, BLOCKED = "PASS", "FAIL", "BLOCKED"
MANIFEST_CHECK = "manifest_checksum"
CSV_COLUMNS = [
    "ticket_id",
    "split",
    "source",
    "label_status",
    "resolution",
    "category_label",
    "impact_label",
    "urgency_label",
    "card_id",
    "writer_id",
    "split_group_id",
    "parent_id",
    "pii_review_status",
    "guideline_version",
    "text_title",
    "text_description",
    "text_normalized",
]


@dataclass(frozen=True)
class GateConfig:
    min_per_category: dict[str, int] = field(default_factory=lambda: dict(TARGETS))
    challenge_target: int = CHALLENGE_TARGET
    writer_share_max: float | None = None  # do nhóm đặt; None = chưa đặt
    kappa_min: dict[str, float | None] = field(
        default_factory=lambda: {"category": None, "impact": None, "urgency": None}
    )  # None = chưa đặt ngưỡng
    calibration_configured: bool = False  # nhóm chưa định mức calibration


def _check(check_id: str, name: str, status: str, detail: str, numbers: dict | None = None):
    return {
        "id": check_id,
        "name": name,
        "status": status,
        "detail": detail,
        "numbers": numbers or {},
    }


def _schema_errors(records: list[dict]) -> list[str]:
    errors = []
    for record in records:
        try:
            TicketRecord.model_validate(record)
        except ValidationError as exc:
            errors.append(f"{record.get('ticket_id')}: {exc.errors()[0]['msg'][:160]}")
    return errors


def run_gate(
    records: list[dict],
    assignment: dict[str, str],
    config: GateConfig,
    *,
    card_focus: dict[str, str],
    fingerprint_again: str | None,
    kappa_report: dict | None,
    manifest_dir: Path | None = None,
) -> dict:
    """Chạy toàn bộ kiểm tra. `records` là mọi bản ghi đầu vào; `assignment` là phân công tập."""
    split_records = [
        dict(r, split=assignment[r["ticket_id"]]) for r in records if r["ticket_id"] in assignment
    ]
    by_split: dict[str, list[dict]] = {s: [] for s in SPLITS}
    for record in split_records:
        by_split[record["split"]].append(record)
    eval_records = [r for s in EVAL_SPLITS for r in by_split[s]]
    checks: list[dict] = []

    # 1. Schema và taxonomy: mọi bản ghi phải qua schema (gồm Category, Impact, Urgency).
    errors = _schema_errors(records)
    if not records:
        checks.append(_check("schema_taxonomy", "Schema và taxonomy", BLOCKED, "Chưa có bản ghi."))
    elif errors:
        checks.append(
            _check(
                "schema_taxonomy",
                "Schema và taxonomy",
                FAIL,
                f"{len(errors)} lỗi.",
                {"errors": errors[:10]},
            )
        )
    else:
        checks.append(
            _check(
                "schema_taxonomy",
                "Schema và taxonomy",
                PASS,
                "Mọi bản ghi qua schema.",
                {"records": len(records)},
            )
        )

    # 2. ticket_id không trùng.
    ids = [r["ticket_id"] for r in records]
    dup = len(ids) - len(set(ids))
    if not records:
        checks.append(
            _check("unique_ticket_id", "ticket_id không trùng", BLOCKED, "Chưa có bản ghi.")
        )
    else:
        status = PASS if dup == 0 else FAIL
        checks.append(
            _check("unique_ticket_id", "ticket_id không trùng", status, f"{dup} ID trùng.")
        )

    # 3. PII đã rà soát. Chưa rà soát là BLOCKED (chờ người), không phải FAIL.
    pending = sum(r["pii_review_status"] == "pending" for r in records)
    flagged = sum(r["pii_review_status"] == "flagged" for r in records)
    if not records:
        checks.append(_check("pii_review", "PII đã rà soát", BLOCKED, "Chưa có bản ghi."))
    elif pending or flagged:
        checks.append(
            _check(
                "pii_review",
                "PII đã rà soát",
                BLOCKED,
                f"Chờ rà soát: {pending} pending, {flagged} flagged.",
                {"pending": pending, "flagged": flagged},
            )
        )
    else:
        checks.append(_check("pii_review", "PII đã rà soát", PASS, "Mọi bản ghi đã rà soát."))

    # 4. Không rò rỉ nhóm giữa các tập.
    where: dict[str, set[str]] = {}
    for record in split_records:
        where.setdefault(record["split_group_id"], set()).add(record["split"])
    leaking = sorted(g for g, s in where.items() if len(s) > 1)
    if not split_records:
        checks.append(
            _check("group_leakage", "Không rò rỉ nhóm", BLOCKED, "Chưa có phân công tập.")
        )
    else:
        status = PASS if not leaking else FAIL
        checks.append(
            _check(
                "group_leakage",
                "Không rò rỉ nhóm",
                status,
                f"{len(leaking)} nhóm nằm ở nhiều tập.",
                {"groups": leaking[:10]},
            )
        )

    # 5. Tập đánh giá: chỉ nguồn thật, chỉ gold.
    bad_source = [r["ticket_id"] for r in eval_records if r["source"] not in {"real", "surveyed"}]
    bad_label = [r["ticket_id"] for r in eval_records if r["label_status"] != "gold"]
    if not eval_records:
        checks.append(
            _check(
                "eval_composition",
                "Thành phần tập đánh giá",
                BLOCKED,
                "Tập đánh giá trống: chưa có gold.",
            )
        )
    else:
        status = PASS if not bad_source and not bad_label else FAIL
        checks.append(
            _check(
                "eval_composition",
                "Thành phần tập đánh giá",
                status,
                f"{len(bad_source)} dòng sai nguồn, {len(bad_label)} dòng không phải gold.",
                {"bad_source": bad_source[:5], "not_gold": bad_label[:5]},
            )
        )

    # 6. Biến thể tổng hợp không nằm ở tập đánh giá và không có cha ở tập đánh giá.
    eval_ids = {r["ticket_id"] for r in eval_records}
    synth_in_eval = [
        r["ticket_id"]
        for r in split_records
        if r["source"] == "synthetic" and r["split"] != "train"
    ]
    synth_parent_eval = [
        r["ticket_id"]
        for r in split_records
        if r["source"] == "synthetic" and r.get("parent_id") in eval_ids
    ]
    if not split_records:
        checks.append(
            _check(
                "synthetic_isolation",
                "Tổng hợp không rò vào đánh giá",
                BLOCKED,
                "Chưa có phân công tập.",
            )
        )
    else:
        bad = synth_in_eval + synth_parent_eval
        status = PASS if not bad else FAIL
        checks.append(
            _check(
                "synthetic_isolation",
                "Tổng hợp không rò vào đánh giá",
                status,
                f"{len(bad)} vi phạm.",
            )
        )

    # 7. Gold chỉ khi đã phân xử (resolution = adjudicated).
    gold = [r for r in split_records if r["label_status"] == "gold"]
    gold_not_adjudicated = [r["ticket_id"] for r in gold if r.get("resolution") != "adjudicated"]
    if not gold:
        checks.append(
            _check("gold_evidence", "Gold có bằng chứng phân xử", BLOCKED, "Chưa có gold nào.")
        )
    else:
        status = PASS if not gold_not_adjudicated else FAIL
        checks.append(
            _check(
                "gold_evidence",
                "Gold có bằng chứng phân xử",
                status,
                f"{len(gold_not_adjudicated)} gold không có phân xử.",
            )
        )

    # 8. Trùng gần giữa tập đánh giá và tập train.
    train_items = [Item(r["ticket_id"], r["text_normalized"]) for r in by_split["train"]]
    eval_items = [Item(r["ticket_id"], r["text_normalized"]) for r in eval_records]
    if not train_items or not eval_items:
        checks.append(
            _check(
                "cross_split_duplicates",
                "Không trùng gần giữa các tập",
                BLOCKED,
                f"Thiếu dữ liệu để so: train {len(train_items)}, đánh giá {len(eval_items)}.",
            )
        )
    else:
        pairs = cross_near_duplicates(eval_items, train_items)
        status = PASS if not pairs else FAIL
        checks.append(
            _check(
                "cross_split_duplicates",
                "Không trùng gần giữa các tập",
                status,
                f"{len(pairs)} cặp ≥ 0,95.",
                {"pairs": pairs[:5]},
            )
        )

    # 9. Mục tiêu tối thiểu theo Category và theo tập.
    shortage: dict[str, dict[str, int]] = {}
    counts: dict[str, dict[str, int]] = {}
    for split in ("train", "validation", "test"):
        counts[split] = {c: 0 for c in CATEGORY_CODES}
        for r in by_split[split]:
            # Mức tối thiểu chỉ đếm mẫu do người viết/nguồn thật tạo ra. Biến thể tổng hợp
            # không được dùng để bù số lượng (chỉ đạo của nhóm); số biến thể báo riêng.
            if r.get("category_label") and r["source"] != "synthetic":
                counts[split][r["category_label"]] += 1
        need = config.min_per_category[split]
        short = {c: need - n for c, n in counts[split].items() if n < need}
        if short:
            shortage[split] = short
    if not split_records:
        checks.append(
            _check(
                "min_per_category", "Đủ mẫu tối thiểu theo Category", BLOCKED, "Chưa có dữ liệu."
            )
        )
    else:
        total_short = sum(sum(v.values()) for v in shortage.values())
        status = PASS if not shortage else BLOCKED
        checks.append(
            _check(
                "min_per_category",
                "Đủ mẫu tối thiểu theo Category",
                status,
                f"Thiếu {total_short} mẫu (ghi theo tập và Category). Thiếu hụt là BLOCKED, "
                f"không bù bằng dữ liệu sinh.",
                {"shortage": shortage, "targets": config.min_per_category},
            )
        )

    # 10. Nhóm lỗi challenge.
    challenge = by_split["challenge"]
    per_group = {g: 0 for g in CHALLENGE_GROUPS}
    for r in challenge:
        tag = FOCUS_TO_CHALLENGE.get(card_focus.get(r.get("card_id") or "", ""))
        if tag in per_group:
            per_group[tag] += 1
    short_groups = {
        g: config.challenge_target - n for g, n in per_group.items() if n < config.challenge_target
    }
    checks.append(
        _check(
            "challenge_groups",
            "Nhóm lỗi challenge",
            BLOCKED if short_groups or not challenge else PASS,
            f"Thiếu mẫu ở {len(short_groups)} nhóm (nhóm chưa có thẻ được ghi là 0).",
            {"per_group": per_group, "shortage": short_groups},
        )
    )

    # 11. Tái lập: chạy phân chia lần hai phải cho cùng kết quả.
    if fingerprint_again is None or not assignment:
        checks.append(
            _check("split_reproducible", "Chia tập tái lập", BLOCKED, "Chưa có phân công để so.")
        )
    else:
        fp = split_fingerprint(assignment)
        status = PASS if fp == fingerprint_again else FAIL
        checks.append(
            _check("split_reproducible", "Chia tập tái lập", status, f"fingerprint {fp[:12]}…")
        )

    # 12. Kappa theo trục với ngưỡng do nhóm đặt.
    paired = (kappa_report or {}).get("paired_samples", 0)
    unset = [axis for axis, value in config.kappa_min.items() if value is None]
    if not paired:
        checks.append(
            _check(
                "kappa",
                "Độ nhất trí A/B (kappa)",
                BLOCKED,
                "Chưa có cặp nhãn A/B độc lập. CHƯA ĐO.",
            )
        )
    elif unset:
        checks.append(
            _check(
                "kappa",
                "Độ nhất trí A/B (kappa)",
                BLOCKED,
                f"Ngưỡng chưa đặt cho: {', '.join(unset)}.",
                {"paired": paired},
            )
        )
    else:
        below = {
            axis: kappa_report[axis]["kappa"]
            for axis in config.kappa_min
            if kappa_report[axis]["kappa"] is not None
            and kappa_report[axis]["kappa"] < config.kappa_min[axis]
        }
        checks.append(
            _check(
                "kappa",
                "Độ nhất trí A/B (kappa)",
                FAIL if below else PASS,
                f"Dưới ngưỡng: {below}" if below else "Đạt ngưỡng đã đặt.",
                {"paired": paired},
            )
        )

    # 13. Tập trung theo người viết.
    if config.writer_share_max is None:
        checks.append(
            _check(
                "writer_concentration",
                "Không tập trung theo người viết",
                BLOCKED,
                "Ngưỡng tỷ lệ người viết chưa đặt.",
            )
        )
    elif not eval_records:
        checks.append(
            _check(
                "writer_concentration",
                "Không tập trung theo người viết",
                BLOCKED,
                "Tập đánh giá trống.",
            )
        )
    else:
        warnings = concentration_warnings(eval_records, config.writer_share_max)
        checks.append(
            _check(
                "writer_concentration",
                "Không tập trung theo người viết",
                FAIL if warnings else PASS,
                "; ".join(warnings) or "Dưới ngưỡng.",
            )
        )

    # 14. Người gán trùng người viết: đã loại khỏi kappa.
    conflicts = [r["ticket_id"] for r in records if r.get("annotator_writer_conflict")]
    excluded = (kappa_report or {}).get("excluded_writer_conflict", 0)
    if not conflicts:
        checks.append(
            _check(
                "writer_annotator_conflict",
                "Người gán không trùng người viết",
                PASS,
                "Không có ca trùng.",
            )
        )
    else:
        status = PASS if excluded >= len(conflicts) else FAIL
        checks.append(
            _check(
                "writer_annotator_conflict",
                "Người gán không trùng người viết",
                status,
                f"{len(conflicts)} ca trùng, {excluded} ca đã loại khỏi kappa.",
            )
        )

    # 15. Mức calibration do nhóm định.
    if not config.calibration_configured:
        checks.append(
            _check(
                "calibration_quota",
                "Mức calibration",
                BLOCKED,
                "Nhóm chưa định mức calibration. Không tự tạo dữ liệu.",
            )
        )
    else:
        checks.append(_check("calibration_quota", "Mức calibration", PASS, "Đã định mức."))

    # 16. Manifest (chỉ có sau khi đóng băng; không tính vào kết quả tổng).
    if manifest_dir is not None and (manifest_dir / "MANIFEST.json").is_file():
        problems = verify_manifest(manifest_dir)
        checks.append(
            _check(
                MANIFEST_CHECK,
                "Manifest và checksum",
                FAIL if problems else PASS,
                "; ".join(problems) or "Khớp.",
            )
        )
    else:
        checks.append(
            _check(
                MANIFEST_CHECK,
                "Manifest và checksum",
                BLOCKED,
                "Chưa đóng băng. Chỉ đóng băng khi gate PASS.",
            )
        )

    gating = [c for c in checks if c["id"] != MANIFEST_CHECK]
    if any(c["status"] == FAIL for c in gating):
        overall = FAIL
    elif any(c["status"] == BLOCKED for c in gating):
        overall = BLOCKED
    else:
        overall = PASS
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "overall": overall,
        "checks": checks,
        "stats": {
            "records": len(records),
            "assigned": len(split_records),
            "by_split": {s: len(v) for s, v in by_split.items()},
            "by_category_train_validation_test": counts,
            "synthetic_train_by_category": {
                c: sum(
                    1
                    for r in by_split["train"]
                    if r["source"] == "synthetic" and r.get("category_label") == c
                )
                for c in CATEGORY_CODES
            },
            "by_source": _count(split_records, "source"),
            "by_label_status": _count(split_records, "label_status"),
            "by_resolution": _count(split_records, "resolution"),
        },
    }


def _count(records: list[dict], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for record in records:
        value = str(record.get(key) or "(trống)")
        out[value] = out.get(value, 0) + 1
    return dict(sorted(out.items()))


def write_dataset(
    split_records: list[dict], out_dir: Path, *, manifest_meta: dict, gate: dict
) -> dict:
    """Ghi JSONL và CSV cho từng tập, cùng MANIFEST.json (SHA-256 từng file). Chỉ gọi khi gate "
    "PASS."""
    out_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, dict] = {}
    for split in SPLITS:
        rows = sorted(
            (r for r in split_records if r["split"] == split), key=lambda r: r["ticket_id"]
        )
        jsonl = out_dir / f"{split}.jsonl"
        csv_path = out_dir / f"{split}.csv"
        write_jsonl(rows, jsonl)
        write_csv([_flat(r) for r in rows], csv_path, CSV_COLUMNS)
        for path in (jsonl, csv_path):
            files[path.name] = {"sha256": sha256_file(path), "rows": len(rows)}
    manifest = {
        **manifest_meta,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "quality_gate": {
            "overall": gate["overall"],
            "checks": {c["id"]: c["status"] for c in gate["checks"]},
        },
        "files": files,
    }
    (out_dir / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def _flat(record: dict) -> dict:
    return {
        column: ("" if record.get(column) is None else record.get(column)) for column in CSV_COLUMNS
    }


def verify_manifest(out_dir: Path) -> list[str]:
    """Kiểm SHA-256 và số dòng của từng file theo MANIFEST.json. Trả về danh sách lỗi (rỗng = "
    "khớp)."""
    manifest = json.loads((out_dir / "MANIFEST.json").read_text(encoding="utf-8"))
    problems = []
    for name, meta in manifest["files"].items():
        path = out_dir / name
        if not path.is_file():
            problems.append(f"thiếu {name}")
            continue
        if sha256_file(path) != meta["sha256"]:
            problems.append(f"SHA lệch {name}")
    return problems


def render_markdown(gate: dict, title: str) -> str:
    """Báo cáo chất lượng dạng Markdown từ kết quả gate. Chỉ ghi số đo, không có số giả."""
    lines = [
        f"# {title}",
        "",
        f"Tạo lúc: {gate['generated_at']}",
        "",
        f"**Kết quả tổng: {gate['overall']}**",
        "",
    ]
    lines += ["| Kiểm tra | Trạng thái | Chi tiết |", "| --- | --- | --- |"]
    for check in gate["checks"]:
        lines.append(f"| {check['name']} | {check['status']} | {check['detail']} |")
    stats = gate["stats"]
    lines += [
        "",
        "## Thống kê",
        "",
        f"- Bản ghi đầu vào: {stats['records']}; đã phân tập: {stats['assigned']}",
        f"- Theo tập: {stats['by_split']}",
        f"- Theo nguồn: {stats['by_source']}",
        f"- Theo trạng thái nhãn: {stats['by_label_status']}",
        f"- Theo resolution: {stats['by_resolution']}",
        "",
    ]
    lines.append(
        "Trạng thái BLOCKED nghĩa là thiếu dữ liệu hoặc chờ quyết định của nhóm. Đây không phải "
        "lỗi dữ liệu."
    )
    return "\n".join(lines) + "\n"
