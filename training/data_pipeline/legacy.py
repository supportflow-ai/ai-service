"""Ánh xạ giá trị của định dạng cũ sang schema mới (data_contract.md mục 7).

Quy tắc: chỉ ánh xạ khi ngữ nghĩa đã đối chiếu được với tài liệu của dự án. Giá trị còn lại bị từ
chối kèm lý do, không đoán. Không sửa file cũ (evaluation/DATASET.md, sample-classification.jsonl).
"""

from __future__ import annotations

from training.data_pipeline.schema import Source, Split

_CONFIRMED_SOURCES: dict[str, Source] = {
    "real": Source.REAL,
    "surveyed": Source.SURVEYED,
    "synthetic": Source.SYNTHETIC,
}
_CONFIRMED_SPLITS: dict[str, Split] = {"train": Split.TRAIN}

# Giá trị có trong tài liệu cũ nhưng chưa đối chiếu được với schema mới. Lý do lấy từ tài liệu.
_PENDING: dict[tuple[str, str], str] = {
    ("source", "public"): (
        "g2 mục 7 ghi 'public'. Schema mới chỉ có public_translated, và chỉ dành cho bản đã dịch "
        "(prompt mục 6.2). Tài liệu không cho biết bản này đã dịch hay chưa."
    ),
    ("split", "dev"): (
        "ml-classifier-plan mục 6.3 dùng 'dev' là tập không gold, tách 20% từ nhóm huấn luyện+dev. "
        "validation của schema mới chỉ nhận gold, nên không khớp."
    ),
    ("split", "gold"): (
        "DATASET.md dùng 'gold' là tên lọc của runner, không phải split. "
        "Giá trị này không cho biết dòng thuộc validation, test hay challenge."
    ),
}


class UnmappedLegacyValue(ValueError):
    """Giá trị cũ chưa có ánh xạ đã xác nhận. Cần quyết định của chủ dự án."""


def _reject(field: str, value: str) -> UnmappedLegacyValue:
    reason = _PENDING.get((field, value), "không có ánh xạ đã xác nhận")
    return UnmappedLegacyValue(f"{field}={value!r} chưa được ánh xạ: {reason}")


def map_legacy_source(value: str) -> Source:
    if value in _CONFIRMED_SOURCES:
        return _CONFIRMED_SOURCES[value]
    raise _reject("source", value)


def map_legacy_split(value: str) -> Split:
    if value in _CONFIRMED_SPLITS:
        return _CONFIRMED_SPLITS[value]
    raise _reject("split", value)
