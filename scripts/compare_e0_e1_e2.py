"""So sánh tổng hợp kết quả E0 (rule), E1 (TF-IDF) và E2 (PhoBERT) trên v1-1488 & v1-batch3-2038.

Cách chạy từ thư mục gốc `ai-service`:
    python scripts/compare_e0_e1_e2.py
    python scripts/compare_e0_e1_e2.py --out evaluation/reports/comparison-e0-e1-e2.md
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPORTS_DIR = REPO_ROOT / "evaluation" / "reports"

MODEL_SPECS: tuple[tuple[str, str, str], ...] = (
    ("E0 · Rule-based", "rule-v1-test.json", "rule-v1-challenge.json"),
    ("E1 · TF-IDF + Linear (v1 · 923)", "ml-v1-test.json", "ml-v1-challenge.json"),
    ("E1 · TF-IDF + Linear (v1.1.0 · 1473)", "ml-v1.1.0-test.json", "ml-v1.1.0-challenge.json"),
    ("E2a · PhoBERT Frozen (v1 · 923)", "e2a-v1-test.json", "e2a-v1-challenge.json"),
    ("E2b · PhoBERT Fine-tune (v1 · 923)", "e2b-v1-test.json", "e2b-v1-challenge.json"),
    ("E2a · PhoBERT Frozen (v1.1.0 · 1473)", "e2a-v1.1.0-test.json", "e2a-v1.1.0-challenge.json"),
    (
        "E2b · PhoBERT Fine-tune (v1.1.0 · 1473)",
        "e2b-v1.1.0-test.json",
        "e2b-v1.1.0-challenge.json",
    ),
    (
        "E3b-Cal · Hybrid TF-IDF + E5 (v1.2.0 · 1473)",
        "ml-hybrid-v1.2.0-test.json",
        "ml-hybrid-v1.2.0-challenge.json",
    ),
)


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _fmt_float(val: float | None, digits: int = 4) -> str:
    return "-" if val is None else f"{val:.{digits}f}"


def _fmt_pct(val: float | None) -> str:
    return "-" if val is None else f"{val * 100:.1f}%"


def _extract_metrics(report: dict[str, Any] | None) -> dict[str, Any]:
    if not report:
        return {}
    cat = report.get("fields", {}).get("category", {})
    key = report.get("keyMetrics", {})
    cal = cat.get("calibration") or {}
    lat = report.get("latencyMs") or {}
    thresholds = report.get("artifact", {}).get("thresholds") or {}
    return {
        "modelVersion": report.get("modelVersion") or "-",
        "tau": thresholds.get("category"),
        "macroF1": key.get("categoryMacroF1", cat.get("macroF1")),
        "accuracy": cat.get("accuracy"),
        "secRecall": key.get("secRecall", cat.get("perClass", {}).get("SEC", {}).get("recall")),
        "coverage": cat.get("coverage"),
        "selectiveAccuracy": cat.get("selectiveAccuracy"),
        "ece": cal.get("ece"),
        "p50Ms": lat.get("p50"),
        "p95Ms": lat.get("p95"),
        "rssMb": report.get("rssMb"),
        "perClass": cat.get("perClass") or {},
    }


def build_markdown(reports_dir: Path) -> str:
    lines: list[str] = [
        "# So sánh mô hình phân loại phiếu IT: E0 vs E1 vs E2 (`v1-1488` & `v1-batch3-2038`)",
        "",
        "## 1. Bảng tổng hợp (`test` 330 mẫu & `challenge` 70 mẫu)",
        "",
        (
            "| Mô hình | Phiên bản | Tau | Test Macro-F1 | Challenge Macro-F1 "
            "| Recall SEC (test / chal) | Coverage (test) | Selective Acc (test) "
            "| ECE (test) | CPU p95 (ms) | RSS (MB) |"
        ),
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    loaded: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    for label, test_name, chal_name in MODEL_SPECS:
        t_data = _extract_metrics(_load_json(reports_dir / test_name))
        c_data = _extract_metrics(_load_json(reports_dir / chal_name))
        if not t_data and not c_data:
            lines.append(
                f"| {label} | *(chưa có report)* | - | - | - | - | - | - | - | - | - |"
            )
            continue
        loaded.append((label, t_data, c_data))
        sec_pair = f"{_fmt_pct(t_data.get('secRecall'))} / {_fmt_pct(c_data.get('secRecall'))}"
        lines.append(
            f"| {label} "
            f"| `{t_data.get('modelVersion', '-')}` "
            f"| {_fmt_float(t_data.get('tau'), 3)} "
            f"| {_fmt_float(t_data.get('macroF1'))} "
            f"| {_fmt_float(c_data.get('macroF1'))} "
            f"| {sec_pair} "
            f"| {_fmt_pct(t_data.get('coverage'))} "
            f"| {_fmt_pct(t_data.get('selectiveAccuracy'))} "
            f"| {_fmt_float(t_data.get('ece'), 3)} "
            f"| {_fmt_float(t_data.get('p95Ms'), 1)} "
            f"| {_fmt_float(t_data.get('rssMb'), 0)} |"
        )

    # Bảng F1 từng lớp trên tập test nếu có từ 2 mô hình trở lên
    if len(loaded) >= 2:
        all_classes = sorted(
            {cls for _, t_data, _ in loaded for cls in t_data.get("perClass", {})}
        )
        if all_classes:
            lines.extend(["", "## 2. F1 từng danh mục trên tập `test`", ""])
            header = "| Danh mục | " + " | ".join(lbl for lbl, _, _ in loaded) + " |"
            sep = "| --- | " + " | ".join("---:" for _ in loaded) + " |"
            lines.extend([header, sep])
            for cls in all_classes:
                vals = [
                    _fmt_float(t_data.get("perClass", {}).get(cls, {}).get("f1"))
                    for _, t_data, _ in loaded
                ]
                lines.append(f"| `{cls}` | " + " | ".join(vals) + " |")

    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="So sánh báo cáo E0, E1 và E2.")
    parser.add_argument("--reports-dir", type=Path, default=DEFAULT_REPORTS_DIR)
    parser.add_argument("--out", type=Path, default=None, help="Ghi thêm bảng ra file Markdown.")
    args = parser.parse_args()

    md = build_markdown(args.reports_dir)
    print(md)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md, encoding="utf-8")
        print(f"Đã ghi báo cáo so sánh: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
