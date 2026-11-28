"""CLI của pipeline dữ liệu. Chạy từ gốc ai-service: `python -m training.data_pipeline --help`.

Thứ tự lệnh và đầu ra: docs/data/data_pipeline_runbook.md.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from training.data_pipeline import (
    blind,
    eval_export,
    labeling,
    pipeline,
    sources,
    stats,
    trainer_export,
    writers,
)
from training.data_pipeline.store import read_csv, read_jsonl, write_csv, write_jsonl


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _emit(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def cmd_fetch(args: argparse.Namespace) -> int:
    target = sources.fetch_tasksource(Path(args.root))
    _emit({"target": str(target), "checks": sources.verify_tasksource(target)})
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    _emit({"verified": sources.verify_tasksource(sources.target_dir(Path(args.root)))})
    return 0


def cmd_stage(args: argparse.Namespace) -> int:
    rows = sources.read_tasksource(sources.target_dir(Path(args.root)))
    write_jsonl(
        (
            {
                "source_id": r.source_id,
                "split_origin": r.split_origin,
                "source_label": r.source_label,
                "text": r.text,
            }
            for r in rows
        ),
        Path(args.out),
    )
    _emit(
        {
            "rows": len(rows),
            "by_split_origin": dict(Counter(r.split_origin for r in rows)),
            "by_source_label": dict(Counter(r.source_label for r in rows)),
            "by_language": dict(Counter(sources.guess_language(r.text) for r in rows)),
            "exact_duplicate_label_conflicts": stats.exact_duplicate_label_conflicts(
                [
                    {"source_id": r.source_id, "text": r.text, "source_label": r.source_label}
                    for r in rows
                ]
            ),
        }
    )
    return 0


def cmd_select(args: argparse.Namespace) -> int:
    rows = sources.read_tasksource(sources.target_dir(Path(args.root)))
    queue = sources.translation_queue_rows(sources.select_for_translation(rows, limit=args.limit))
    write_csv(queue, Path(args.out), sources.TRANSLATION_COLUMNS)
    _emit({"selected": len(queue), "limit": args.limit})
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    report = pipeline.run(pipeline.load_config(Path(args.config)), at=_now())
    _emit(report["stats"])
    return 0


def cmd_template(args: argparse.Namespace) -> int:
    records = read_jsonl(Path(args.records))
    batches = labeling.annotation_batches(records, args.annotator, args.batch_size)
    out = Path(args.out_dir)
    for number, batch in enumerate(batches, start=1):
        write_csv(batch, out / f"{args.annotator}_lot{number:02d}.csv", labeling.ANNOTATION_COLUMNS)
    _emit(
        {
            "annotator_id": args.annotator,
            "batches": len(batches),
            "rows": sum(len(b) for b in batches),
        }
    )
    return 0


def cmd_merge(args: argparse.Namespace) -> int:
    records = read_jsonl(Path(args.records))
    ann_a, err_a = labeling.read_annotations(Path(args.a))
    ann_b, err_b = labeling.read_annotations(Path(args.b))
    adjudications, err_adj = (
        labeling.read_adjudications(Path(args.adjudication))
        if args.adjudication and Path(args.adjudication).is_file()
        else ({}, [])
    )
    result = labeling.merge_labels(records, ann_a, ann_b, adjudications)
    out = Path(args.out_dir)
    write_jsonl(result["records"], out / "adjudicated.jsonl")
    write_csv(result["queue"], out / "adjudication_queue.csv", labeling.QUEUE_COLUMNS)
    kappa = labeling.agreement_report(ann_a, ann_b, writers.writer_by_ticket(records))
    (out / "agreement.json").write_text(
        json.dumps(kappa, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    report = {
        "stats": result["stats"],
        "excluded": result["excluded"],
        "missing": result["missing"],
        "invalid": result["invalid"],
        "annotation_errors": {"a": err_a, "b": err_b, "adjudication": err_adj},
        "agreement_paired": kappa["paired_samples"],
    }
    (out / "merge_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _emit(report["stats"] | {"queue": len(result["queue"])})
    return 0


def cmd_variants(args: argparse.Namespace) -> int:
    report = pipeline.run_variants(pipeline.load_config(Path(args.config)), Path(args.adjudicated))
    _emit({"variants": report["variants"], "skipped": len(report["skipped"])})
    return 0


def cmd_assign(args: argparse.Namespace) -> int:
    cards = read_csv(Path(args.cards))
    roster = [
        r["writer_alias"].strip() for r in read_csv(Path(args.roster)) if r["writer_alias"].strip()
    ]
    assignments, report = writers.assign_cards(
        cards, roster, per_card=args.per_card, seed=args.seed
    )
    write_csv(assignments, Path(args.out), ["writer_id", "card_id", "category_expected", "status"])
    _emit(report)
    return 0


def cmd_progress(args: argparse.Namespace) -> int:
    config = pipeline.load_config(Path(args.config))
    records = pipeline.load_pool(config.work_dir / "processed")
    card_category, card_focus = pipeline.load_card_maps(config.scenario_cards)
    annotated_a = set(labeling.read_annotations(Path(args.a))[0]) if args.a else set()
    annotated_b = set(labeling.read_annotations(Path(args.b))[0]) if args.b else set()
    report = stats.progress_report(records, card_category, card_focus, annotated_a, annotated_b)
    out = config.work_dir / "processed" / "progress.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _emit({"human_records": report["human_records"], "progress_file": str(out)})
    return 0


def cmd_split(args: argparse.Namespace) -> int:
    config = pipeline.load_config(Path(args.config))
    result = pipeline.run_split(
        config,
        gate_report=None,
        report_md=Path(args.report_md) if args.report_md else None,
    )
    _emit({"overall": result["overall"], "assigned": len(result["assignment"]["assignment"])})
    return 0


def cmd_pii_queue(args: argparse.Namespace) -> int:
    _emit(pipeline.run_pii_queue(pipeline.load_config(Path(args.config))))
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    try:
        _emit(pipeline.run_audit(pipeline.load_config(Path(args.config))))
    except (RuntimeError, ValueError) as exc:
        print(f"Từ chối: {exc}", file=sys.stderr)
        return 2
    return 0


def cmd_promote(args: argparse.Namespace) -> int:
    try:
        report = pipeline.run_promote(
            pipeline.load_config(Path(args.config)),
            audit_review=Path(args.audit_review) if args.audit_review else None,
        )
    except (RuntimeError, ValueError) as exc:
        print(f"Từ chối: {exc}", file=sys.stderr)
        return 2
    _emit(
        {
            "policy": report["policy"],
            "promoted": report["promoted"],
            "promoted_agreement": report["promoted_agreement"],
            "skipped": len(report["skipped"]),
        }
    )
    return 0


def cmd_agreement(args: argparse.Namespace) -> int:
    ann_a, _ = labeling.read_annotations(Path(args.a))
    ann_b, _ = labeling.read_annotations(Path(args.b))
    _emit(labeling.agreement_report(ann_a, ann_b))
    return 0


def cmd_freeze(args: argparse.Namespace) -> int:
    try:
        manifest = pipeline.freeze_dataset(pipeline.load_config(Path(args.config)))
    except RuntimeError as exc:
        print(f"Từ chối: {exc}", file=sys.stderr)
        return 2
    _emit({"data_version": manifest["data_version"], "files": manifest["files"]})
    return 0


def cmd_export_trainer(args: argparse.Namespace) -> int:
    config_path = Path(args.config)
    try:
        config = pipeline.load_config(config_path)
        manifest = trainer_export.export_for_trainer(
            config.work_dir / "v1", Path(args.out), trainer_export.load_governance(config_path)
        )
    except RuntimeError as exc:
        print(f"Từ chối: {exc}", file=sys.stderr)
        return 2
    _emit({"version": manifest["version"], "files": manifest["files"]})
    return 0


def cmd_export_runner(args: argparse.Namespace) -> int:
    config = pipeline.load_config(Path(args.config))
    splits = tuple(part.strip() for part in args.splits.split(",") if part.strip())
    try:
        manifest = eval_export.export_for_runner(config.work_dir / "v1", Path(args.out), splits)
    except RuntimeError as exc:
        print(f"Từ chối: {exc}", file=sys.stderr)
        return 2
    _emit({"version": manifest["version"], "splits": manifest["splits"]})
    return 0


def cmd_blind_pass(args: argparse.Namespace) -> int:
    try:
        summary = blind.blind_pass(
            Path(args.lot), Path(args.out), annotator_id=args.annotator, seed=args.seed
        )
    except RuntimeError as exc:
        print(f"Từ chối: {exc}", file=sys.stderr)
        return 2
    _emit(summary)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m training.data_pipeline")
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name: str, help_text: str, func, *args: tuple[str, dict]) -> None:
        p = sub.add_parser(name, help=help_text)
        for flag, kwargs in args:
            p.add_argument(flag, **kwargs)
        p.set_defaults(func=func)

    add(
        "fetch-tasksource",
        "Tải file đã ghim revision, kiểm SHA-256",
        cmd_fetch,
        ("--root", {"default": "data/raw"}),
    )
    add(
        "verify-tasksource",
        "Kiểm SHA-256 file đã tải",
        cmd_verify,
        ("--root", {"default": "data/raw"}),
    )
    add(
        "stage-tasksource",
        "Đọc parquet, ghi bản nhập, thống kê và trùng có nhãn mâu thuẫn",
        cmd_stage,
        ("--root", {"default": "data/raw"}),
        ("--out", {"required": True}),
    )
    add(
        "select-translation",
        "Chọn mẫu để dịch thủ công",
        cmd_select,
        ("--root", {"default": "data/raw"}),
        ("--limit", {"type": int, "default": 200}),
        ("--out", {"required": True}),
    )
    add(
        "run",
        "Chạy phần tự động đến bản chuẩn (curated)",
        cmd_run,
        ("--config", {"required": True}),
    )
    add(
        "annotation-template",
        "Mẫu gán nhãn theo lô cho một người",
        cmd_template,
        ("--records", {"required": True}),
        ("--annotator", {"required": True}),
        ("--out-dir", {"required": True}),
        ("--batch-size", {"type": int, "default": 50}),
    )
    add(
        "merge-labels",
        "Gộp hai file nhãn, hàng đợi phân xử, kappa",
        cmd_merge,
        ("--records", {"required": True}),
        ("--a", {"required": True}),
        ("--b", {"required": True}),
        ("--adjudication", {"default": ""}),
        ("--out-dir", {"required": True}),
    )
    add(
        "make-variants",
        "Sinh biến thể tổng hợp từ bản đã gộp nhãn",
        cmd_variants,
        ("--config", {"required": True}),
        ("--adjudicated", {"required": True}),
    )
    add(
        "assign-cards",
        "Phân thẻ cho người viết (bí danh), mỗi thẻ nhiều người viết",
        cmd_assign,
        ("--cards", {"required": True}),
        ("--roster", {"required": True}),
        ("--per-card", {"type": int, "default": 2}),
        ("--seed", {"type": int, "default": 20261120}),
        ("--out", {"required": True}),
    )
    add(
        "progress",
        "Báo cáo tiến độ theo Category so với mục tiêu",
        cmd_progress,
        ("--config", {"required": True}),
        ("--a", {"default": ""}),
        ("--b", {"default": ""}),
    )
    add(
        "split",
        "Chia tập theo nhóm, kiểm tái lập, chạy quality gate",
        cmd_split,
        ("--config", {"required": True}),
        ("--report-md", {"default": ""}),
    )
    add(
        "freeze",
        "Đóng băng v1 và MANIFEST.json (chỉ khi gate PASS)",
        cmd_freeze,
        ("--config", {"required": True}),
    )
    add(
        "export-trainer",
        "Xuất v1 sang dạng trainer đọc. Trường quản trị lấy từ [governance]",
        cmd_export_trainer,
        ("--config", {"required": True}),
        ("--out", {"required": True}),
    )
    add(
        "blind-pass",
        "Lượt gán mù thứ hai: xáo trộn dòng, xóa mọi nhãn của lượt trước, đặt annotator_id mới",
        cmd_blind_pass,
        ("--lot", {"required": True}),
        ("--annotator", {"required": True}),
        ("--seed", {"type": int, "required": True}),
        ("--out", {"required": True}),
    )
    add(
        "export-runner",
        "Xuất v1 sang JSONL cho runner đánh giá. Tập test bị niêm phong, không đọc",
        cmd_export_runner,
        ("--config", {"required": True}),
        ("--out", {"required": True}),
        ("--splits", {"default": "validation,challenge"}),
    )
    add(
        "pii-queue",
        "Hàng đợi rà soát PII cho ca đã gộp nhãn",
        cmd_pii_queue,
        ("--config", {"required": True}),
    )
    add(
        "audit-agreement",
        "Kịch bản B: lấy mẫu ca đồng thuận để người làm chính kiểm",
        cmd_audit,
        ("--config", {"required": True}),
    )
    add(
        "promote-gold",
        "Gán gold theo chính sách đã chọn (B cần lô đã kiểm mẫu)",
        cmd_promote,
        ("--config", {"required": True}),
        ("--audit-review", {"default": ""}),
    )
    add(
        "agreement",
        "Cohen's kappa theo trục giữa hai file nhãn",
        cmd_agreement,
        ("--a", {"required": True}),
        ("--b", {"required": True}),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    # Console Windows mặc định cp1252: in tiếng Việt (help, JSON) sẽ lỗi nếu không ép UTF-8.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
