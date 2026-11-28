"""Nguồn dữ liệu (prompt mục 6): tasksource, bản dịch đã kiểm, biểu mẫu người viết.

Quy tắc chung:
- Dữ liệu gốc (`data/raw/...`) chỉ đọc. Mọi bước kiểm SHA-256 theo revision đã ghim trước khi đọc.
- Không gọi dịch vụ ngoài. Bản dịch chỉ được nhập khi người kiểm (khác người dịch) đã đánh dấu.
- Dữ liệu nguồn công khai không có ngày tạo gốc. `created_at` là thời điểm lấy dữ liệu, không phải
  thời điểm tạo ticket (docs/data/data_sources.md mục 5).
- Người viết được nhận diện bằng bí danh `writer_id` (W-...). Không lưu danh tính thật.
"""

from __future__ import annotations

import json
import re
import shutil
import urllib.request
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from langdetect import DetectorFactory, LangDetectException, detect_langs

from supportflow_ai.adapters.classifiers.ml.text import (
    PREPROCESSING_VERSION,
    compose_input,
    normalize,
)
from training.data_pipeline.preprocess import (
    MAX_CHARS,
    derive_title,
    prepare,
    reject_reason,
)
from training.data_pipeline.store import read_csv, sha256_file, sha256_text

TASKSOURCE_ID = "tasksource/it-support-tickets"
TASKSOURCE_DIRNAME = "tasksource-it-support-tickets"
TASKSOURCE_REVISION = "e0bbdcb96c84feaa394aaae9c48f8ba4b818451b"  # đã kiểm 2026-11-20
TASKSOURCE_LICENSE = "CC BY 4.0"
TASKSOURCE_DOI = "10.5281/zenodo.7648117"
TASKSOURCE_FILES: dict[str, str] = {  # SHA-256 đã kiểm trên revision ghim
    "README.md": "5a40b610c3ec6e87f9681f841441c75a7082855e2c1a9bf4953bce1acc1f4af3",
    "data/train-00000-of-00001.parquet": (
        "4d5ba276d4c4c7b2d0990a408630112df8467c57112173d39c6029b18efccc97"
    ),
    "data/test-00000-of-00001.parquet": (
        "988dbef79ea053389d17b32dcb5bccf510112e01356660f30969c0e728e176a8"
    ),
}
TASKSOURCE_EXPECTED_ROWS = 2229  # train 1572 + test 657 (đã kiểm 2026-11-20)
TASKSOURCE_EXPECTED_LABELS = 7
TASKSOURCE_BASE_URL = (
    f"https://huggingface.co/datasets/{TASKSOURCE_ID}/resolve/{TASKSOURCE_REVISION}"
)

# Ngưỡng xác suất của langdetect. Dưới ngưỡng thì ghi `unknown`, không đoán.
LANGUAGE_MIN_PROBABILITY = 0.9
WRITER_ID_RE = re.compile(r"^W-[A-Za-z0-9]{2,12}$")
TRANSLATION_COLUMNS = [
    "bilingual_link_id",
    "source_id",
    "source_language_guess",
    "text_original",
    "text_vi",
    "translator_id",
    "checker_id",
    "checked_status",
    "check_note",
]
WRITER_COLUMNS = [
    "writer_id",
    "card_id",
    "title",
    "description",
    "consent_form",
    "consent_confirmed",
    "contains_personal_info",
    "source_kind",
]
# Cặp bắt buộc giữa nguồn và mã biểu mẫu đồng ý (D15, phương án b). Sai cặp thì từ chối dòng.
CONSENT_FOR_SOURCE_KIND = {
    "surveyed": "CONSENT-2026-01",
    "single_author_pilot": "CONSENT-2026-01-SA",
}
LICENSE_FOR_SOURCE_KIND = {
    "surveyed": "dữ liệu khảo sát nội bộ, theo biểu mẫu đồng ý",
    "single_author_pilot": "dữ liệu tự viết pilot một người, theo biểu mẫu CONSENT-2026-01-SA",
}


@dataclass(frozen=True)
class SourceRow:
    source_id: str  # tasksource-{split}-{chỉ số}, không phải ID gốc
    split_origin: str  # train hoặc test của tác giả
    text: str  # văn bản gốc, không sửa
    source_label: str  # nhãn gốc của tác giả, KHÔNG phải taxonomy SupportFlow


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def target_dir(root: Path) -> Path:
    """Thư mục chứa một revision: root/tasksource-it-support-tickets/<revision>."""
    return root / TASKSOURCE_DIRNAME / TASKSOURCE_REVISION


def verify_tasksource(target: Path) -> dict[str, str]:
    """Kiểm SHA-256 từng file đã ghim. Ném lỗi nếu thiếu file hoặc lệch."""
    checks: dict[str, str] = {}
    for rel, expected in TASKSOURCE_FILES.items():
        path = target / rel
        if not path.is_file():
            raise FileNotFoundError(f"Thiếu file nguồn: {rel}")
        actual = sha256_file(path)
        if actual != expected:
            raise ValueError(f"SHA-256 lệch với revision {TASKSOURCE_REVISION}: {rel}")
        checks[rel] = actual
    return checks


def fetch_tasksource(root: Path) -> Path:
    """Tải file đã ghim vào root/<dirname>/<revision>. Bỏ qua file đã đúng SHA. Ghi "
    "provenance.json."""
    target = target_dir(root)
    for rel, expected in TASKSOURCE_FILES.items():
        path = target / rel
        if path.is_file() and sha256_file(path) == expected:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        url = f"{TASKSOURCE_BASE_URL}/{rel}"
        # User-Agent mặc định của urllib: không gửi thông tin dự án ra ngoài.
        with urllib.request.urlopen(url, timeout=120) as resp, part.open("wb") as out:
            shutil.copyfileobj(resp, out)
        if sha256_file(part) != expected:
            part.unlink()
            raise ValueError(f"Tải về nhưng SHA-256 lệch: {rel}")
        part.replace(path)
    payload = {
        "dataset": TASKSOURCE_ID,
        "revision": TASKSOURCE_REVISION,
        "url": f"https://huggingface.co/datasets/{TASKSOURCE_ID}",
        "license": TASKSOURCE_LICENSE,
        "doi": TASKSOURCE_DOI,
        "citation": (
            "Benitez Pereira, L. S. (2022). Classification of IT Support Tickets. Zenodo. "
            f"doi:{TASKSOURCE_DOI}"
        ),
        "fetched_at": _now(),
        "files": {
            rel: {"sha256": sha, "bytes": (target / rel).stat().st_size}
            for rel, sha in TASKSOURCE_FILES.items()
        },
        "note": "Dữ liệu gốc chỉ đọc. Không sửa file trong thư mục này.",
    }
    (target / "provenance.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return target


def read_tasksource(target: Path) -> list[SourceRow]:
    """Đọc hai file parquet sau khi kiểm SHA. Kiểm số dòng và số nhãn với giá trị đã xác minh."""
    import pyarrow.parquet as pq

    verify_tasksource(target)
    rows: list[SourceRow] = []
    names_seen: set[tuple[str, ...]] = set()
    for split in ("train", "test"):
        table = pq.read_table(target / f"data/{split}-00000-of-00001.parquet")
        meta = json.loads(table.schema.metadata[b"huggingface"])
        names = tuple(meta["info"]["features"]["label"]["names"])
        names_seen.add(names)
        texts = table.column("text").to_pylist()
        labels = table.column("label").to_pylist()
        for index, (text, label) in enumerate(zip(texts, labels, strict=True)):
            rows.append(
                SourceRow(
                    source_id=f"tasksource-{split}-{index:05d}",
                    split_origin=split,
                    text=text,
                    source_label=names[label],
                )
            )
    if len(rows) != TASKSOURCE_EXPECTED_ROWS:
        raise ValueError(f"Số dòng {len(rows)} khác giá trị đã xác minh {TASKSOURCE_EXPECTED_ROWS}")
    if len(names_seen) != 1 or len(next(iter(names_seen))) != TASKSOURCE_EXPECTED_LABELS:
        raise ValueError("Nhãn của hai file không khớp hoặc không đủ 7 nhãn")
    return rows


def guess_language(text: str) -> str:
    """Mã ngôn ngữ ISO 639-1 do langdetect (chạy local, seed cố định) trả về, hoặc `unknown`.

    Dưới ngưỡng LANGUAGE_MIN_PROBABILITY thì trả `unknown`. Kết quả đo ở docs/data/data_sources.md.
    """
    DetectorFactory.seed = 0
    try:
        top = detect_langs(text)[0]
    except LangDetectException:
        return "unknown"
    return top.lang if top.prob >= LANGUAGE_MIN_PROBABILITY else "unknown"


def select_for_translation(
    rows: list[SourceRow], limit: int, min_chars: int = 30, max_chars: int = 600
) -> list[SourceRow]:
    """Chọn để dịch. Bỏ trùng chính xác, bỏ quá ngắn hoặc quá dài, luân phiên theo nhãn gốc."""
    seen: set[str] = set()
    by_label: dict[str, list[SourceRow]] = defaultdict(list)
    for row in sorted(rows, key=lambda r: r.source_id):
        key = normalize(row.text)
        if key in seen:
            continue
        seen.add(key)
        if min_chars <= len(row.text) <= max_chars:
            by_label[row.source_label].append(row)
    selected: list[SourceRow] = []
    labels = sorted(by_label)
    while len(selected) < limit and any(by_label.values()):
        for label in labels:
            if by_label[label] and len(selected) < limit:
                selected.append(by_label[label].pop(0))
    return selected


def translation_queue_rows(selected: list[SourceRow]) -> list[dict[str, str]]:
    """Mẫu cho người dịch. Không có nhãn gốc để tránh thiên lệch khi gán lại nhãn."""
    rows = []
    for row in selected:
        masked = prepare(row.text).text
        rows.append(
            {
                "bilingual_link_id": f"BL-{row.source_id}",
                "source_id": row.source_id,
                "source_language_guess": guess_language(masked),
                "text_original": masked,
                "text_vi": "",
                "translator_id": "",
                "checker_id": "",
                "checked_status": "pending",
                "check_note": "",
            }
        )
    return rows


def _public_record(source_id: str, original: str, translated: str, language: str, at: str) -> dict:
    orig = prepare(original)
    vi = prepare(translated)
    title = derive_title(vi.text)
    return {
        "ticket_id": f"PT-{source_id}",
        "created_at": at,
        "source": "public_translated",
        "text_title": title,
        "text_description": vi.text,
        "text_normalized": compose_input(title, vi.text, max_chars=MAX_CHARS),
        "text_original": orig.text,
        "source_language": language,
        "bilingual_link_id": f"BL-{source_id}",
        "label_status": "draft",
        "guideline_version": "CAT-2026-01",
        "provenance": {
            "license": TASKSOURCE_LICENSE,
            "consent": f"public-dataset-cc-by-4.0 doi:{TASKSOURCE_DOI}",
            "source_revision": TASKSOURCE_REVISION,
            "checksum": sha256_text(orig.text),
        },
        "split_group_id": f"PT-{source_id}",
        "split": "train",
        "pii_review_status": "flagged" if (orig.pii_flagged or vi.pii_flagged) else "pending",
        "preprocessing_version": PREPROCESSING_VERSION,
    }


def import_translations(path: Path, at: str) -> tuple[list[dict], list[dict[str, str]]]:
    """Nhập bản dịch đã kiểm. Từ chối dòng chưa kiểm, thiếu bản dịch, hoặc người kiểm trùng "
    "người dịch."""
    records: list[dict] = []
    rejected: list[dict[str, str]] = []
    for row in read_csv(path):
        reason = None
        if row["checked_status"] != "checked":
            reason = f"checked_status={row['checked_status']!r}"
        elif not row["text_vi"].strip():
            reason = "thiếu text_vi"
        elif not row["checker_id"].strip():
            reason = "thiếu checker_id"
        elif row["checker_id"] == row["translator_id"]:
            reason = "người kiểm trùng người dịch"
        else:
            reason = reject_reason(row["text_vi"])
        if reason:
            rejected.append({"source_id": row["source_id"], "reason": reason})
            continue
        language = row["source_language_guess"] or "unknown"
        records.append(
            _public_record(row["source_id"], row["text_original"], row["text_vi"], language, at)
        )
    return records, rejected


def _writer_record(index: int, row: dict[str, str], at: str) -> dict:
    title = prepare(row["title"])
    desc = prepare(row["description"])
    return {
        "ticket_id": f"SV-{index:05d}",
        "created_at": at,
        "source": row["source_kind"],
        "text_title": title.text,
        "text_description": desc.text,
        "text_normalized": compose_input(title.text, desc.text, max_chars=MAX_CHARS),
        "label_status": "draft",
        "guideline_version": "CAT-2026-01",
        "provenance": {
            "license": LICENSE_FOR_SOURCE_KIND[row["source_kind"]],
            "consent": row["consent_form"],
            "source_revision": "writer-template-v1",
            "checksum": sha256_text(row["title"] + "\n" + row["description"]),
        },
        "split_group_id": row["card_id"],
        "card_id": row["card_id"],
        "writer_id": row["writer_id"],
        "split": "train",
        "pii_review_status": "flagged" if (title.pii_flagged or desc.pii_flagged) else "pending",
        "preprocessing_version": PREPROCESSING_VERSION,
    }


def import_writer_submissions(
    path: Path, cards_path: Path, at: str
) -> tuple[list[dict], list[dict[str, str]]]:
    """Nhập biểu mẫu người viết. Yêu cầu đồng ý, bí danh hợp lệ, không tự nhận thông tin cá nhân."""
    valid_cards = {row["card_id"] for row in read_csv(cards_path)}
    records: list[dict] = []
    rejected: list[dict[str, str]] = []
    for index, row in enumerate(read_csv(path), start=1):
        reason = None
        if row["consent_confirmed"] != "yes" or not row["consent_form"].strip():
            reason = "thiếu đồng ý hoặc biểu mẫu đồng ý"
        elif row["source_kind"] not in CONSENT_FOR_SOURCE_KIND:
            reason = "source_kind không hợp lệ"
        elif CONSENT_FOR_SOURCE_KIND[row["source_kind"]] != row["consent_form"].strip():
            reason = "source_kind không khớp mã biểu mẫu đồng ý"
        elif row["contains_personal_info"] != "no":
            reason = "người viết tự báo có thông tin cá nhân"
        elif not WRITER_ID_RE.match(row["writer_id"]):
            reason = "writer_id không đúng dạng bí danh W-xxxx"
        elif row["card_id"] not in valid_cards:
            reason = f"card_id {row['card_id']!r} không có trong bộ thẻ"
        elif reject_reason(row["title"]) or reject_reason(row["description"]):
            reason = "tiêu đề hoặc mô tả rỗng hoặc quá dài"
        if reason:
            rejected.append({"row": str(index), "reason": reason})
            continue
        records.append(_writer_record(index, row, at))
    return records, rejected
