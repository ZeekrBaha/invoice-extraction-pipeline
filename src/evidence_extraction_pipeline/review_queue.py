from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import NAMESPACE_URL, uuid5

from evidence_extraction_pipeline.provenance import ExtractedField


@dataclass(frozen=True)
class ReviewQueueItem:
    id: str
    tenant_id: str
    extraction_run_id: str
    status: str
    field_paths: list[str]
    priority: int
    needs_review_reasons: dict[str, str]
    created_at: datetime


@dataclass
class ReviewQueueService:
    items: list[ReviewQueueItem] = field(default_factory=list)

    def enqueue_if_needed(
        self,
        *,
        tenant_id: str,
        extraction_run_id: str,
        fields: list[ExtractedField],
    ) -> ReviewQueueItem | None:
        review_fields = [field for field in fields if field.is_review_required]
        if not review_fields:
            return None

        field_paths = [field.field_path for field in review_fields]
        reasons = {
            field.field_path: field.needs_review_reason or "review required"
            for field in review_fields
        }
        item = ReviewQueueItem(
            id=str(uuid5(NAMESPACE_URL, f"{tenant_id}:{extraction_run_id}:{','.join(field_paths)}")),
            tenant_id=tenant_id,
            extraction_run_id=extraction_run_id,
            status="pending",
            field_paths=field_paths,
            priority=self._priority(review_fields),
            needs_review_reasons=reasons,
            created_at=datetime.now(UTC),
        )
        self.items.append(item)
        return item

    def _priority(self, fields: list[ExtractedField]) -> int:
        if any(field.validation_failures for field in fields):
            return 10
        return 5
