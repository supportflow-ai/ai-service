"""Lọc và chuẩn hóa phần IT từ bộ ticket_700_v7 sang định dạng train của ai-service.

Chỉ đọc `ticket_700_v7_for_human_review/ticket_700_v7.jsonl`, không sửa dữ liệu gốc.
Xuất các tệp đã lọc vào `data/staging/ticket_700_v7_it/` (bị .gitignore chặn).
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from supportflow_ai.adapters.classifiers.ml.text import normalize  # noqa: E402
from supportflow_ai.domain.classification import Category, Impact, Urgency  # noqa: E402
from training.data_pipeline.dedup import Item, deduplicate  # noqa: E402
from training.data_pipeline.pii import mask_pii  # noqa: E402

VALID_CATEGORIES = frozenset(c.value for c in Category)
VALID_IMPACTS = frozenset(i.value for i in Impact)
VALID_URGENCIES = frozenset(u.value for u in Urgency)
IT_DEPTS = frozenset({"IT_Helpdesk", "InfoSec", "App_Support"})

DEFAULT_INPUT = REPO_ROOT.parent / "ticket_700_v7_for_human_review" / "ticket_700_v7.jsonl"
DEFAULT_OUT = REPO_ROOT / "data" / "staging" / "ticket_354_v7_it"


def _split_title_description(row: dict) -> tuple[str, str]:
    text = (row.get("text_for_training_v7") or row.get("text") or "").strip()
    if "\n" in text:
        title, desc = text.split("\n", 1)
        return title.strip(), desc.strip()
    return text, ""


def _normalize_severity(value: str | None, valid: frozenset[str]) -> str | None:
    if value in valid:
        return value
    return None


def prepare(
    input_path: Path, out_dir: Path, candidates_path: Path | None = None
) -> dict:
    if not input_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy tệp nguồn: {input_path}")

    out_dir.mkdir(parents=True, exist_ok=True)
    raw_rows = [
        json.loads(line)
        for line in input_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    candidates_map: dict[str, str] = {}
    if candidates_path and candidates_path.is_file():
        with candidates_path.open("r", encoding="utf-8-sig", newline="") as f:
            for crow in csv.DictReader(f):
                tid = (crow.get("ticket_id") or "").strip()
                scat = (crow.get("suggested_category_11") or "").strip()
                if tid and scat in VALID_CATEGORIES:
                    candidates_map[tid] = scat

    it_rows: list[dict] = []
    null_it_candidates: list[dict] = []
    excluded_non_it = 0
    excluded_clarification = 0
    pii_hits_count = 0

    for row in raw_rows:
        cat = row.get("ai_review_category_11") or candidates_map.get(row["ticket_id"])
        prio = row.get("ai_review_priority")
        depts = row.get("ai_review_department_labels") or []

        if prio is None:
            excluded_clarification += 1
            continue

        if cat not in VALID_CATEGORIES:
            if any(d in IT_DEPTS for d in depts):
                title, desc = _split_title_description(row)
                null_it_candidates.append(
                    {
                        "ticket_id": row["ticket_id"],
                        "departments": ", ".join(depts),
                        "title": title,
                        "description": desc,
                        "suggested_category_11": "",
                        "notes": row.get("ai_review_routing_reason") or "",
                    }
                )
            else:
                excluded_non_it += 1
            continue

        title, desc = _split_title_description(row)
        masked_title = mask_pii(title)
        masked_desc = mask_pii(desc)
        title = masked_title.text
        desc = masked_desc.text
        hits = sorted(set(masked_title.counts) | set(masked_desc.counts))
        if hits or masked_title.flagged or masked_desc.flagged:
            pii_hits_count += 1

        group_id = (
            row.get("split_group_id_v7")
            or row.get("split_group_id")
            or row["ticket_id"]
        )
        it_rows.append(
            {
                "id": row["ticket_id"],
                "title": title,
                "description": desc,
                "category": cat,
                "impact": _normalize_severity(row.get("ai_review_impact"), VALID_IMPACTS),
                "urgency": _normalize_severity(row.get("ai_review_urgency"), VALID_URGENCIES),
                "split": "train",
                "split_group_id": str(group_id),
                "source": "synthetic",
                "_pii_hits": ",".join(hits),
                "_departments": ", ".join(depts),
                "_priority_v7": prio,
                "_in_review_queue_165": bool(row.get("review_v7_decision")),
            }
        )

    dedup_items = [
        Item(
            ticket_id=r["id"],
            normalized=normalize(f"{r['title']}\n{r['description']}"),
        )
        for r in it_rows
    ]
    dedup_res = deduplicate(dedup_items, threshold=0.95)
    dup_pairs = dedup_res.near_duplicate_pairs

    count = len(it_rows)
    train_jsonl_path = out_dir / f"ticket_{count}_v7_it_train.jsonl"
    trainer_fields = (
        "id", "title", "description", "category", "impact", "urgency",
        "split", "split_group_id", "source",
    )
    train_lines = [
        json.dumps({k: r[k] for k in trainer_fields}, ensure_ascii=False)
        for r in it_rows
    ]
    train_jsonl_path.write_bytes(("\n".join(train_lines) + "\n").encode("utf-8"))

    review_csv_path = out_dir / f"ticket_{count}_v7_it_review.csv"
    with review_csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "category", "impact", "urgency", "split_group_id",
                "departments", "pii_hits", "title", "description",
                "human_decision", "human_category", "human_note",
            ],
        )
        writer.writeheader()
        for r in it_rows:
            writer.writerow(
                {
                    "id": r["id"],
                    "category": r["category"],
                    "impact": r["impact"] or "",
                    "urgency": r["urgency"] or "",
                    "split_group_id": r["split_group_id"],
                    "departments": r["_departments"],
                    "pii_hits": r["_pii_hits"],
                    "title": r["title"],
                    "description": r["description"],
                    "human_decision": "",
                    "human_category": "",
                    "human_note": "",
                }
            )

    candidates_csv_path = out_dir / "ticket_115_v7_it_candidates_null.csv"
    if null_it_candidates:
        with candidates_csv_path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=[
                    "ticket_id", "departments", "title", "description",
                    "suggested_category_11", "notes",
                ],
            )
            writer.writeheader()
            writer.writerows(null_it_candidates)

    cat_counts = dict(sorted(Counter(r["category"] for r in it_rows).items()))
    missing_cats = sorted(VALID_CATEGORIES - set(cat_counts))
    report = {
        "input_total": len(raw_rows),
        "it_train_exported": len(it_rows),
        "excluded_clarification_null_priority": excluded_clarification,
        "excluded_non_it": excluded_non_it,
        "null_category_but_it_dept_candidates": len(null_it_candidates),
        "pii_heuristic_flagged": pii_hits_count,
        "exact_duplicates_detected": len(dedup_res.removed),
        "near_duplicate_pairs_ge_0_95": len(dup_pairs),
        "category_distribution": cat_counts,
        "missing_categories": missing_cats,
        "outputs": {
            "train_jsonl": str(train_jsonl_path.relative_to(REPO_ROOT)),
            "review_csv": str(review_csv_path.relative_to(REPO_ROOT)),
            "candidates_null_csv": str(candidates_csv_path.relative_to(REPO_ROOT)),
        },
    }
    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--candidates",
        type=Path,
        default=DEFAULT_OUT / "ticket_115_v7_it_candidates_filled.csv",
    )
    args = parser.parse_args()
    report = prepare(args.input, args.out_dir, args.candidates)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
