"""Schema lõi của dữ liệu huấn luyện và đánh giá (docs/data/data_contract.md).

Chỉ kiểm cấu trúc và nhất quán nhãn của từng bản ghi. Category, Impact và Urgency dùng lại enum
của domain để không lệch với hợp đồng v1; Priority không phải trường nhãn và bị từ chối.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    ValidationInfo,
    field_validator,
    model_validator,
)

from supportflow_ai.domain.classification import Category, Impact, Urgency


class Source(StrEnum):
    REAL = "real"
    SURVEYED = "surveyed"
    PUBLIC_TRANSLATED = "public_translated"
    SYNTHETIC = "synthetic"
    SINGLE_AUTHOR_PILOT = "single_author_pilot"


class LabelStatus(StrEnum):
    DRAFT = "draft"
    ADJUDICATED = "adjudicated"
    GOLD = "gold"


class Resolution(StrEnum):
    """Cách hai nhãn độc lập được chốt. `agreement`: hai người gán giống nhau trên mọi trục."""

    AGREEMENT = "agreement"
    ADJUDICATED = "adjudicated"


class Split(StrEnum):
    TRAIN = "train"
    VALIDATION = "validation"
    CALIBRATION = "calibration"
    TEST = "test"
    CHALLENGE = "challenge"


class Tier(StrEnum):
    L1 = "L1"
    L2 = "L2"
    L3 = "L3"


class RecordFlag(StrEnum):
    NEEDS_CONTEXT = "needs-context"
    SKIP = "skip"
    MULTI_INTENT = "multi-intent"


class PiiReviewStatus(StrEnum):
    PENDING = "pending"
    REVIEWED = "reviewed"
    FLAGGED = "flagged"


class AffectedScope(StrEnum):
    INDIVIDUAL = "individual"
    GROUP = "group"
    DEPARTMENT = "department"
    ORGANIZATION = "organization"
    UNKNOWN = "unknown"


class YesNoUnknown(StrEnum):
    YES = "yes"
    NO = "no"
    UNKNOWN = "unknown"


class Deadline(StrEnum):
    NONE = "none"
    TODAY = "today"
    SOON = "soon"
    UNKNOWN = "unknown"


class InfraDomain(StrEnum):
    SERVER = "server"
    NETWORK = "network"
    APPLICATION = "application"
    ENDPOINT = "endpoint"
    NONE = "none"


AXES: tuple[str, ...] = ("category", "impact", "urgency")
CATEGORY_CODES: tuple[str, ...] = tuple(item.value for item in Category)
EVALUATION_SPLITS = frozenset({Split.VALIDATION, Split.CALIBRATION, Split.TEST, Split.CHALLENGE})
DERIVED_SOURCES = frozenset({Source.SYNTHETIC, Source.PUBLIC_TRANSLATED})
# Nguồn chỉ được ở split train (D15, phương án b). So sánh chuỗi với bản ghi thô.
TRAIN_ONLY_SOURCES = frozenset(
    {Source.SYNTHETIC, Source.PUBLIC_TRANSLATED, Source.SINGLE_AUTHOR_PILOT}
)
TRAIN_ONLY_SOURCE_VALUES = frozenset(source.value for source in TRAIN_ONLY_SOURCES)
# Quyết định ngày 2026-11-20: gold chưa cho phép cho ca hai người gán trùng nhau
# (resolution=agreement).
# Chỉ đổi khi nhóm có quyết định bằng văn bản.
# Kịch bản A (mặc định, quy định hiện tại): gold chỉ từ ca có phân xử.
GOLD_ALLOWED_RESOLUTIONS = frozenset({Resolution.ADJUDICATED})
# Kịch bản B (chưa bật): gold cho cả ca đồng thuận, nhưng chỉ khi lô đã được kiểm mẫu chấp nhận.
# Chỉ dùng qua ngữ cảnh validation khi nhóm chọn `gold_policy = "agreement_audited"`.
GOLD_RESOLUTIONS_AUDITED = frozenset({Resolution.ADJUDICATED, Resolution.AGREEMENT})
WRITER_ID_PATTERN = r"^W-[A-Za-z0-9]{2,12}$"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Signals(_Strict):
    affected_scope: AffectedScope
    service_blocked: YesNoUnknown
    workaround: YesNoUnknown
    deadline: Deadline
    sensitive_security: StrictBool
    infra_domain: InfraDomain


class Provenance(_Strict):
    license: str = Field(min_length=1)
    consent: str = Field(min_length=1)
    source_revision: str = Field(min_length=1)
    checksum: str = Field(pattern=r"^[a-f0-9]{64}$")


class AxisLabels(_Strict):
    """Nhãn của một người gán trên ba trục. Mỗi trục có thể là null (bỏ trống)."""

    category: Category | None = None
    impact: Impact | None = None
    urgency: Urgency | None = None


class GuidelineVersions(_Strict):
    """Phiên bản hướng dẫn theo trục: Category dùng CAT-, Impact và Urgency dùng SEV- (g2)."""

    category: str = Field(pattern=r"^CAT-\d{4}-\d{2}$")
    impact: str = Field(pattern=r"^SEV-\d{4}-\d{2}$")
    urgency: str = Field(pattern=r"^SEV-\d{4}-\d{2}$")


class TicketRecord(_Strict):
    # Schema lõi (data_contract.md mục 2).
    ticket_id: str = Field(min_length=1)
    created_at: datetime
    source: Source
    text_title: str = Field(min_length=1)
    text_description: str = Field(min_length=1)
    text_normalized: str = Field(min_length=1)
    text_segmented: str | None = None
    category_label: Category | None = None
    impact_label: Impact | None = None
    urgency_label: Urgency | None = None
    tier_label: Tier | None = None
    signals: Signals | None = None
    requester_category: Category | None = None
    agent_final_category: Category | None = None
    label_status: LabelStatus
    annotator_ids: list[str] = Field(default_factory=list)
    guideline_version: str = Field(min_length=1)
    provenance: Provenance
    split_group_id: str = Field(min_length=1)
    split: Split
    # Schema mở rộng (data_contract.md mục 3). Không đổi schema lõi.
    parent_id: str | None = None
    source_language: str | None = None
    text_original: str | None = None
    flags: list[RecordFlag] = Field(default_factory=list)
    label_a: AxisLabels | None = None
    label_b: AxisLabels | None = None
    resolution: Resolution | None = None
    adjudication_reason: str | None = None
    guideline_versions: GuidelineVersions | None = None
    audit_batch_id: str | None = Field(default=None, min_length=1)
    writer_id: str | None = Field(default=None, pattern=WRITER_ID_PATTERN)
    card_id: str | None = Field(default=None, min_length=1)
    annotator_writer_conflict: list[str] = Field(default_factory=list)
    pii_review_status: PiiReviewStatus = PiiReviewStatus.PENDING
    preprocessing_version: str | None = None
    bilingual_link_id: str | None = None

    @field_validator("created_at")
    @classmethod
    def _created_at_is_utc(cls, value: datetime) -> datetime:
        if value.utcoffset() != timedelta(0):
            raise ValueError("created_at phải là thời điểm UTC có múi giờ (offset 0)")
        return value

    @model_validator(mode="after")
    def _check_label_invariants(self, info: ValidationInfo) -> TicketRecord:
        context = info.context or {}
        allowed = context.get("gold_resolutions", GOLD_ALLOWED_RESOLUTIONS)
        problems = label_errors(self, gold_resolutions=allowed)
        if problems:
            raise ValueError("; ".join(problems))
        return self


def disagreed_axes(record: TicketRecord) -> tuple[str, ...]:
    """Các trục mà hai người gán cho nhãn khác nhau (null được coi là một giá trị)."""
    if record.label_a is None or record.label_b is None:
        return ()
    return tuple(
        axis for axis in AXES if getattr(record.label_a, axis) != getattr(record.label_b, axis)
    )


def label_errors(
    record: TicketRecord, gold_resolutions: frozenset[Resolution] = GOLD_ALLOWED_RESOLUTIONS
) -> list[str]:
    """Các lỗi nhất quán làm bản ghi không hợp lệ (data_contract.md mục 7)."""
    errors: list[str] = []
    flags = set(record.flags)

    if record.source in TRAIN_ONLY_SOURCES and record.split is not Split.TRAIN:
        errors.append(
            "source synthetic/public_translated/single_author_pilot chỉ được ở split train"
        )
    if record.source is Source.SYNTHETIC and not record.parent_id:
        errors.append("synthetic cần parent_id")
    if record.source is Source.PUBLIC_TRANSLATED and not (
        record.text_original and record.bilingual_link_id
    ):
        errors.append("public_translated cần text_original và bilingual_link_id")

    if record.split in EVALUATION_SPLITS and record.label_status is not LabelStatus.GOLD:
        errors.append("split đánh giá chỉ nhận label_status=gold")

    if record.guideline_versions is not None and (
        record.guideline_versions.category != record.guideline_version
    ):
        errors.append("guideline_versions.category phải khớp guideline_version")

    if not set(record.annotator_writer_conflict) <= set(record.annotator_ids):
        errors.append("annotator_writer_conflict phải là tập con của annotator_ids")

    if record.label_status is LabelStatus.DRAFT:
        if record.resolution is not None:
            errors.append("draft không được có resolution")
    else:
        if record.resolution is None:
            errors.append("adjudicated/gold cần resolution (agreement hoặc adjudicated)")
        if record.label_a is None or record.label_b is None:
            errors.append("adjudicated/gold cần label_a và label_b")
        if len(set(record.annotator_ids)) < 2:
            errors.append("adjudicated/gold cần ít nhất 2 annotator_ids khác nhau")
        disagreed = disagreed_axes(record)
        if record.resolution is Resolution.AGREEMENT:
            if disagreed:
                errors.append(f"resolution=agreement nhưng bất đồng ở trục {', '.join(disagreed)}")
            if record.adjudication_reason:
                errors.append("resolution=agreement không được có adjudication_reason")
        if record.resolution is Resolution.ADJUDICATED:
            if not disagreed:
                errors.append("resolution=adjudicated cần có bất đồng ở ít nhất một trục")
            elif not record.adjudication_reason:
                errors.append(f"bất đồng ở trục {', '.join(disagreed)} cần adjudication_reason")
        if record.label_a is not None and record.label_b is not None:
            final = {
                "category": record.category_label,
                "impact": record.impact_label,
                "urgency": record.urgency_label,
            }
            for axis in AXES:
                agreed = getattr(record.label_a, axis)
                if agreed == getattr(record.label_b, axis) and final[axis] != agreed:
                    errors.append(f"nhãn cuối của trục {axis} khác nhãn hai người gán thống nhất")

    if record.label_status is LabelStatus.GOLD:
        if record.resolution not in gold_resolutions:
            errors.append("gold chưa được phép với resolution=agreement (chờ quyết định của nhóm)")
        if record.resolution is Resolution.AGREEMENT and not record.audit_batch_id:
            errors.append("gold ca agreement cần audit_batch_id (lô đã được kiểm mẫu chấp nhận)")
        if record.category_label is None:
            errors.append("gold cần category_label")
        if record.pii_review_status is not PiiReviewStatus.REVIEWED:
            errors.append("gold cần pii_review_status=reviewed")
        if flags & {RecordFlag.NEEDS_CONTEXT, RecordFlag.SKIP}:
            errors.append("gold không được mang cờ needs-context hoặc skip")
        if record.guideline_versions is None:
            errors.append("gold cần guideline_versions theo trục")

    return errors


def review_warnings(record: TicketRecord) -> tuple[str, ...]:
    """Cảnh báo cần rà soát thủ công; không làm bản ghi bị loại (data_contract.md mục 7)."""
    warnings: list[str] = []
    if record.signals is not None:
        if record.signals.sensitive_security and record.category_label not in (
            None,
            Category.SEC,
        ):
            warnings.append("sensitive_security=true nhưng category không phải SEC")
        if record.signals.infra_domain is InfraDomain.SERVER and (
            record.category_label is Category.NET
        ):
            warnings.append("infra_domain=server nhưng category=NET: kiểm tra có phải lỗi mạng")
    return tuple(warnings)
