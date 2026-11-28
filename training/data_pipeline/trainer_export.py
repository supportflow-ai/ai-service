"""Xuất v1 đã đóng băng sang dạng mà trainer đọc (`training/classifier/train.py`).

Ánh xạ tên trường theo `docs/data/data_contract.md` mục 9. Trường quản trị của MANIFEST lấy từ
`[governance]` trong cấu hình. Trường nào chưa khai báo thì từ chối xuất, không tự điền.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

from training.data_pipeline.quality import verify_manifest
from training.data_pipeline.schema import TRAIN_ONLY_SOURCE_VALUES
from training.data_pipeline.store import sha256_file

# Nhóm khai báo các trường này (D7, D12). `version` và `guidelineVersion` lấy từ v1.
GOVERNANCE_FIELDS = (
    "source", "licenseOrApproval", "owner", "access", "retention", "deidentification",
)

# Tên trường của trainer -> tên trường của schema v1.
ROW_MAP = {
    "id": "ticket_id",
    "title": "text_title",
    "description": "text_description",
    "category": "category_label",
    "impact": "impact_label",
    "urgency": "urgency_label",
    "split": "split",
    "split_group_id": "split_group_id",
    "source": "source",
}
OPTIONAL_FIELDS = frozenset({"impact", "urgency"})


def load_governance(config: Path) -> dict[str, str]:
    """Bảng `[governance]`. Thiếu bảng thì trả về rỗng và việc xuất bị từ chối."""
    data = tomllib.loads(config.read_text(encoding="utf-8"))
    return {key: str(value).strip() for key, value in data.get("governance", {}).items()}


def export_for_trainer(v1_dir: Path, out_dir: Path, governance: dict[str, str]) -> dict:
    missing = [field for field in GOVERNANCE_FIELDS if not governance.get(field)]
    if missing:
        raise RuntimeError("Thiếu trường trong [governance]: " + ", ".join(missing))
    problems = verify_manifest(v1_dir)
    if problems:
        raise RuntimeError(f"v1 không khớp MANIFEST: {problems}")
    if out_dir.exists() and any(out_dir.iterdir()):
        raise RuntimeError(f"Thư mục đích không trống: {out_dir}")
    v1 = json.loads((v1_dir / "MANIFEST.json").read_text(encoding="utf-8"))

    out_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, dict] = {}
    for src in sorted(v1_dir.glob("*.jsonl")):
        lines = []
        for number, line in enumerate(src.read_text(encoding="utf-8").splitlines(), start=1):
            row = json.loads(line)
            if row["source"] in TRAIN_ONLY_SOURCE_VALUES and row["split"] != "train":
                raise RuntimeError(f"{src.name}:{number}: nguồn {row['source']} chỉ ở train")
            mapped = {
                dst: (row.get(name) or None) if dst in OPTIONAL_FIELDS else row[name]
                for dst, name in ROW_MAP.items()
            }
            lines.append(json.dumps(mapped, ensure_ascii=False))
        if not lines:
            continue
        path = out_dir / src.name
        # write_bytes để giữ đúng byte đã băm (write_text trên Windows đổi \n thành \r\n).
        path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
        files[src.name] = {"sha256": sha256_file(path), "samples": len(lines)}

    manifest = {
        "version": v1["data_version"],
        "guidelineVersion": "; ".join(sorted(set(v1["guideline_version"].values()))),
        **{field: governance[field] for field in GOVERNANCE_FIELDS},
        "files": files,
    }
    (out_dir / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest
