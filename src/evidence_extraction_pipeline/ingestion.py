from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from hashlib import sha256
from uuid import NAMESPACE_URL, uuid5

from evidence_extraction_pipeline.parsing import ParseArtifact
from evidence_extraction_pipeline.provenance import ExtractedField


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
    processed_at: datetime | None = None


@dataclass(frozen=True)
class IngestResult:
    document_version_id: str
    file_sha256: str
    created: bool


@dataclass
class InMemoryIngestionRepository:
    document_versions: dict[tuple[str, str], DocumentVersion] = field(default_factory=dict)
    raw_bytes_by_document_version_id: dict[str, bytes] = field(default_factory=dict)
    parse_artifacts_by_document_version_id: dict[str, ParseArtifact] = field(default_factory=dict)
    extracted_fields_by_run_id: dict[str, list[ExtractedField]] = field(default_factory=dict)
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
            if event.status != "pending":
                continue
            processing_event = replace(
                event,
                status="processing",
                attempt_count=event.attempt_count + 1,
                locked_by=worker_id,
                locked_at=now,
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
                )
                return
        raise KeyError(f"outbox event not found: {event_id}")

    def get_raw_text(self, document_version_id: str) -> str:
        raw_bytes = self.raw_bytes_by_document_version_id[document_version_id]
        return raw_bytes.decode("utf-8")

    def save_parse_artifact(self, artifact: ParseArtifact) -> None:
        self.parse_artifacts_by_document_version_id[artifact.document_version_id] = artifact

    def get_parse_artifact(self, document_version_id: str) -> ParseArtifact | None:
        return self.parse_artifacts_by_document_version_id.get(document_version_id)

    def save_extracted_fields(self, extraction_run_id: str, fields: list[ExtractedField]) -> None:
        self.extracted_fields_by_run_id[extraction_run_id] = fields

    def get_extracted_fields(self, extraction_run_id: str) -> list[ExtractedField]:
        return self.extracted_fields_by_run_id.get(extraction_run_id, [])

    def get_run_ids_for_document(self, document_version_id: str) -> list[str]:
        """Return extraction run IDs whose fields were sourced from this document version."""
        result = []
        for run_id, fields in self.extracted_fields_by_run_id.items():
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
            del self.extracted_fields_by_run_id[run_id]

        # Remove associated outbox events
        self.outbox_events = [
            e for e in self.outbox_events
            if e.payload.get("document_version_id") != document_version_id
        ]
        return True


class IngestionService:
    def __init__(self, repository: InMemoryIngestionRepository):
        self.repository = repository

    def ingest_upload(
        self,
        *,
        tenant_id: str,
        uploaded_by: str,
        filename: str,
        content_type: str,
        raw_bytes: bytes,
    ) -> IngestResult:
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
