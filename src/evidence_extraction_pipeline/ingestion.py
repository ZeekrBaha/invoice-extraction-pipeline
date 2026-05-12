from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import NAMESPACE_URL, uuid5

from evidence_extraction_pipeline.parsing import ParseArtifact
from evidence_extraction_pipeline.provenance import ExtractedField
from evidence_extraction_pipeline.review_queue import ReviewQueueItem
from evidence_extraction_pipeline.corrections import CorrectionEvent


DEFAULT_MAX_UPLOAD_BYTES = 25 * 1024 * 1024
DEFAULT_MAX_PDF_PAGES = 25
DEFAULT_OUTBOX_LOCK_SECONDS = 300


class IngestionRejected(ValueError):
    pass


@dataclass(frozen=True)
class DocumentVersion:
    id: str
    tenant_id: str
    uploaded_by: str
    filename: str
    content_type: str
    file_sha256: str
    byte_size: int
    created_at: datetime
    file_path: str | None = None


@dataclass(frozen=True)
class OutboxEvent:
    id: str
    tenant_id: str
    event_type: str
    aggregate_id: str
    idempotency_key: str
    payload: dict[str, str]
    created_at: datetime
    status: str = "pending"
    attempt_count: int = 0
    locked_by: str | None = None
    locked_at: datetime | None = None
    locked_until: datetime | None = None
    processed_at: datetime | None = None
    last_error: str | None = None


@dataclass(frozen=True)
class IngestResult:
    document_version_id: str
    file_sha256: str
    created: bool


@dataclass(frozen=True)
class ExtractionRunRecord:
    id: str
    tenant_id: str
    document_version_id: str
    schema_type: str
    schema_version: str
    prompt_hash: str | None
    extract_model: str | None
    verify_model: str | None
    status: str
    tokens: dict = field(default_factory=dict)
    latency_ms: int | None = None
    cost_usd: float | None = None


@dataclass
class InMemoryIngestionRepository:
    document_versions: dict[tuple[str, str], DocumentVersion] = field(default_factory=dict)
    raw_bytes_by_document_version_id: dict[str, bytes] = field(default_factory=dict)
    parse_artifacts_by_document_version_id: dict[str, ParseArtifact] = field(default_factory=dict)
    extraction_runs_by_id: dict[str, ExtractionRunRecord] = field(default_factory=dict)
    extracted_fields_by_run_id: dict[str, list[ExtractedField]] = field(default_factory=dict)
    review_queue_items_by_id: dict[str, ReviewQueueItem] = field(default_factory=dict)
    correction_events_by_id: dict[str, CorrectionEvent] = field(default_factory=dict)
    outbox_events: list[OutboxEvent] = field(default_factory=list)

    def find_document_version(self, tenant_id: str, file_sha256: str) -> DocumentVersion | None:
        return self.document_versions.get((tenant_id, file_sha256))

    def save_document_version_with_outbox(self, document_version: DocumentVersion, raw_bytes: bytes) -> None:
        self.document_versions[(document_version.tenant_id, document_version.file_sha256)] = document_version
        self.raw_bytes_by_document_version_id[document_version.id] = raw_bytes
        event_idempotency_key = f"parse_document:{document_version.id}"
        self.outbox_events.append(
            OutboxEvent(
                id=str(uuid5(NAMESPACE_URL, event_idempotency_key)),
                tenant_id=document_version.tenant_id,
                event_type="parse_document",
                aggregate_id=document_version.id,
                idempotency_key=event_idempotency_key,
                payload={"document_version_id": document_version.id},
                created_at=document_version.created_at,
            )
        )

    def document_version_count(self) -> int:
        return len(self.document_versions)

    def outbox_event_count(self) -> int:
        return len(self.outbox_events)

    def claim_pending_outbox_events(self, *, worker_id: str, limit: int) -> list[OutboxEvent]:
        claimed: list[OutboxEvent] = []
        now = datetime.now(UTC)
        for index, event in enumerate(self.outbox_events):
            if len(claimed) >= limit:
                break
            expired_processing = (
                event.status == "processing"
                and (event.locked_until is None or event.locked_until < now)
            )
            if event.status != "pending" and not expired_processing:
                continue
            processing_event = replace(
                event,
                status="processing",
                attempt_count=event.attempt_count + 1,
                locked_by=worker_id,
                locked_at=now,
                locked_until=now + timedelta(seconds=DEFAULT_OUTBOX_LOCK_SECONDS),
                processed_at=None,
            )
            self.outbox_events[index] = processing_event
            claimed.append(processing_event)
        return claimed

    def mark_outbox_event_processed(self, event_id: str) -> None:
        now = datetime.now(UTC)
        for index, event in enumerate(self.outbox_events):
            if event.id == event_id:
                self.outbox_events[index] = replace(
                    event,
                    status="processed",
                    processed_at=now,
                    locked_by=None,
                    locked_at=None,
                    locked_until=None,
                )
                return
        raise KeyError(f"outbox event not found: {event_id}")

    def mark_outbox_event_failed(self, event_id: str, error: str) -> None:
        now = datetime.now(UTC)
        for index, event in enumerate(self.outbox_events):
            if event.id == event_id:
                self.outbox_events[index] = replace(
                    event,
                    status="failed",
                    processed_at=now,
                    locked_by=None,
                    locked_at=None,
                    locked_until=None,
                    last_error=error,
                )
                return
        raise KeyError(f"outbox event not found: {event_id}")

    def get_document_version_by_id(self, document_version_id: str) -> DocumentVersion | None:
        for document_version in self.document_versions.values():
            if document_version.id == document_version_id:
                return document_version
        return None

    def get_raw_bytes(self, document_version_id: str) -> bytes:
        return self.raw_bytes_by_document_version_id[document_version_id]

    def get_raw_text(self, document_version_id: str) -> str:
        raw_bytes = self.raw_bytes_by_document_version_id[document_version_id]
        return raw_bytes.decode("utf-8")

    def save_parse_artifact(self, artifact: ParseArtifact) -> None:
        self.parse_artifacts_by_document_version_id[artifact.document_version_id] = artifact

    def get_parse_artifact(self, document_version_id: str) -> ParseArtifact | None:
        return self.parse_artifacts_by_document_version_id.get(document_version_id)

    def save_extraction_run(self, run: ExtractionRunRecord) -> None:
        self.extraction_runs_by_id[run.id] = run

    def get_extraction_run(self, extraction_run_id: str) -> ExtractionRunRecord | None:
        return self.extraction_runs_by_id.get(extraction_run_id)

    def update_extraction_run_metrics(
        self,
        extraction_run_id: str,
        *,
        tokens: dict,
        cost_usd: float,
        latency_ms: int,
    ) -> None:
        run = self.extraction_runs_by_id[extraction_run_id]
        self.extraction_runs_by_id[extraction_run_id] = replace(
            run,
            tokens=tokens,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
        )

    def save_extracted_fields(self, extraction_run_id: str, fields: list[ExtractedField]) -> None:
        self.extracted_fields_by_run_id[extraction_run_id] = fields

    def get_extracted_fields(self, extraction_run_id: str) -> list[ExtractedField]:
        return self.extracted_fields_by_run_id.get(extraction_run_id, [])

    def add_correction_event_id_to_field(
        self,
        *,
        extraction_run_id: str,
        field_path: str,
        correction_event_id: str,
    ) -> None:
        fields = self.extracted_fields_by_run_id.get(extraction_run_id, [])
        updated: list[ExtractedField] = []
        for field in fields:
            if field.field_path != field_path:
                updated.append(field)
                continue
            event_ids = list(field.correction_event_ids)
            if correction_event_id not in event_ids:
                event_ids.append(correction_event_id)
            updated.append(field.model_copy(update={"correction_event_ids": event_ids}))
        self.extracted_fields_by_run_id[extraction_run_id] = updated

    def save_review_queue_item(self, item: ReviewQueueItem) -> None:
        self.review_queue_items_by_id[item.id] = item

    def list_review_queue_items(self, *, tenant_id: str | None = None) -> list[ReviewQueueItem]:
        items = list(self.review_queue_items_by_id.values())
        if tenant_id is not None:
            items = [item for item in items if item.tenant_id == tenant_id]
        return sorted(items, key=lambda item: item.priority, reverse=True)

    def claim_review_queue_item(
        self,
        *,
        item_id: str,
        reviewer_id: str,
        lock_duration_seconds: int,
    ) -> ReviewQueueItem | None:
        item = self.review_queue_items_by_id.get(item_id)
        if item is None:
            return None
        now = datetime.now(UTC)
        if item.status not in ("pending", "locked"):
            return None
        if item.status == "locked" and item.locked_by != reviewer_id:
            if item.locked_until is not None and now <= item.locked_until:
                return None
        locked = replace(
            item,
            status="locked",
            locked_by=reviewer_id,
            locked_until=now + timedelta(seconds=lock_duration_seconds),
        )
        self.review_queue_items_by_id[item_id] = locked
        return locked

    def release_review_queue_item(
        self,
        *,
        item_id: str,
        reviewer_id: str,
    ) -> ReviewQueueItem | None:
        item = self.review_queue_items_by_id.get(item_id)
        if item is None or item.locked_by != reviewer_id:
            return None
        released = replace(item, status="pending", locked_by=None, locked_until=None)
        self.review_queue_items_by_id[item_id] = released
        return released

    def save_correction_event(self, event: CorrectionEvent) -> None:
        self.correction_events_by_id[event.id] = event

    def get_correction_event(self, event_id: str) -> CorrectionEvent | None:
        return self.correction_events_by_id.get(event_id)

    def update_correction_promotion_status(
        self,
        event_id: str,
        *,
        promotion_status: str,
    ) -> CorrectionEvent | None:
        event = self.correction_events_by_id.get(event_id)
        if event is None:
            return None
        updated = replace(event, promotion_status=promotion_status)
        self.correction_events_by_id[event_id] = updated
        return updated

    def bulk_update_correction_promotion_status(
        self,
        event_ids: list[str],
        *,
        promotion_status: str,
    ) -> list[CorrectionEvent]:
        updated: list[CorrectionEvent] = []
        for event_id in event_ids:
            event = self.update_correction_promotion_status(
                event_id,
                promotion_status=promotion_status,
            )
            if event is not None:
                updated.append(event)
        return updated

    def list_trusted_correction_events(self, *, field_path: str) -> list[CorrectionEvent]:
        return [
            event
            for event in self.correction_events_by_id.values()
            if event.promotion_status == "trusted_patch" and event.field_path == field_path
        ]

    def get_run_ids_for_document(self, document_version_id: str) -> list[str]:
        """Return extraction run IDs whose fields were sourced from this document version."""
        result = [
            run_id
            for run_id, run in self.extraction_runs_by_id.items()
            if run.document_version_id == document_version_id
        ]
        for run_id, fields in self.extracted_fields_by_run_id.items():
            if run_id in result:
                continue
            for f in fields:
                if f.source and f.source.document_version_id == document_version_id:
                    result.append(run_id)
                    break
        return result

    def delete_document(self, document_version_id: str) -> bool:
        """Cascade-delete everything associated with a document version. Returns True if found."""
        # Find and remove the document version record
        key_to_remove = None
        for key, dv in self.document_versions.items():
            if dv.id == document_version_id:
                key_to_remove = key
                break
        if key_to_remove is None:
            return False

        del self.document_versions[key_to_remove]
        self.raw_bytes_by_document_version_id.pop(document_version_id, None)
        self.parse_artifacts_by_document_version_id.pop(document_version_id, None)

        # Cascade to extraction runs
        run_ids = self.get_run_ids_for_document(document_version_id)
        for run_id in run_ids:
            self.extracted_fields_by_run_id.pop(run_id, None)
            self.extraction_runs_by_id.pop(run_id, None)

        self.review_queue_items_by_id = {
            item_id: item
            for item_id, item in self.review_queue_items_by_id.items()
            if item.extraction_run_id not in run_ids
        }
        self.correction_events_by_id = {
            event_id: event
            for event_id, event in self.correction_events_by_id.items()
            if not any(event.extracted_field_id.startswith(f"{run_id}:") for run_id in run_ids)
        }

        # Remove associated outbox events
        self.outbox_events = [
            e for e in self.outbox_events
            if e.payload.get("document_version_id") != document_version_id
        ]
        return True


class IngestionService:
    def __init__(
        self,
        repository: InMemoryIngestionRepository,
        *,
        max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
        max_pdf_pages: int = DEFAULT_MAX_PDF_PAGES,
    ):
        self.repository = repository
        self.max_upload_bytes = max_upload_bytes
        self.max_pdf_pages = max_pdf_pages

    def ingest_upload(
        self,
        *,
        tenant_id: str,
        uploaded_by: str,
        filename: str,
        content_type: str,
        raw_bytes: bytes,
    ) -> IngestResult:
        self._validate_upload(
            filename=filename,
            content_type=content_type,
            raw_bytes=raw_bytes,
        )
        file_hash = sha256(raw_bytes).hexdigest()
        existing = self.repository.find_document_version(tenant_id, file_hash)
        if existing is not None:
            return IngestResult(
                document_version_id=existing.id,
                file_sha256=existing.file_sha256,
                created=False,
            )

        document_version = DocumentVersion(
            id=str(uuid5(NAMESPACE_URL, f"{tenant_id}:{file_hash}")),
            tenant_id=tenant_id,
            uploaded_by=uploaded_by,
            filename=filename,
            content_type=content_type,
            file_sha256=file_hash,
            byte_size=len(raw_bytes),
            created_at=datetime.now(UTC),
        )
        self.repository.save_document_version_with_outbox(document_version, raw_bytes)
        return IngestResult(
            document_version_id=document_version.id,
            file_sha256=file_hash,
            created=True,
        )

    def _validate_upload(
        self,
        *,
        filename: str,
        content_type: str,
        raw_bytes: bytes,
    ) -> None:
        if not raw_bytes:
            raise IngestionRejected("upload is empty")
        if len(raw_bytes) > self.max_upload_bytes:
            raise IngestionRejected(
                f"upload is too large: {len(raw_bytes)} bytes > {self.max_upload_bytes}"
            )
        is_pdf = content_type == "application/pdf" or filename.lower().endswith(".pdf")
        if is_pdf and not raw_bytes.startswith(b"%PDF-"):
            raise IngestionRejected("PDF upload is missing a valid PDF signature")
        if is_pdf:
            page_count = _safe_pdf_page_count(raw_bytes)
            if page_count is not None and page_count > self.max_pdf_pages:
                raise IngestionRejected(
                    f"PDF has too many pages: {page_count} > {self.max_pdf_pages}"
                )


def _safe_pdf_page_count(raw_bytes: bytes) -> int | None:
    try:
        import fitz

        doc = fitz.open(stream=raw_bytes, filetype="pdf")
        page_count = doc.page_count
        doc.close()
        return page_count
    except Exception:
        return None
