from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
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
    locked_by: str | None = None
    locked_until: datetime | None = None


DEFAULT_LOCK_DURATION_SECONDS = 300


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

    def list_pending(self, *, tenant_id: str | None = None) -> list[ReviewQueueItem]:
        results: list[ReviewQueueItem] = []
        now = datetime.now(UTC)
        for item in self.items:
            if item.status not in ("pending", "locked"):
                continue
            if tenant_id is not None and item.tenant_id != tenant_id:
                continue
            if item.status == "locked" and item.locked_until is not None and now > item.locked_until:
                expired = replace(item, status="pending", locked_by=None, locked_until=None)
                self.items[self.items.index(item)] = expired
                results.append(expired)
                continue
            results.append(item)
        results.sort(key=lambda i: i.priority, reverse=True)
        return results

    def claim(
        self,
        *,
        item_id: str,
        reviewer_id: str,
        lock_duration_seconds: int = DEFAULT_LOCK_DURATION_SECONDS,
    ) -> ReviewQueueItem | None:
        now = datetime.now(UTC)
        for index, item in enumerate(self.items):
            if item.id != item_id:
                continue
            if item.status not in ("pending", "locked"):
                return None
            if item.status == "locked":
                if item.locked_by != reviewer_id and item.locked_until is not None and now <= item.locked_until:
                    return None
            locked = replace(
                item,
                status="locked",
                locked_by=reviewer_id,
                locked_until=now + timedelta(seconds=lock_duration_seconds),
            )
            self.items[index] = locked
            return locked
        return None

    def release(self, *, item_id: str, reviewer_id: str) -> ReviewQueueItem | None:
        for index, item in enumerate(self.items):
            if item.id != item_id:
                continue
            if item.locked_by != reviewer_id:
                return None
            released = replace(item, status="pending", locked_by=None, locked_until=None)
            self.items[index] = released
            return released
        return None
