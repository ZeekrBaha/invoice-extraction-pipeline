from datetime import UTC, datetime

from evidence_extraction_pipeline.ingestion import (
    InMemoryIngestionRepository,
    IngestionService,
    OutboxEvent,
)
from evidence_extraction_pipeline.parsing import TextParser
from evidence_extraction_pipeline.workers.parse_worker import ParseWorker


class ContextTrackingRepository(InMemoryIngestionRepository):
    def __init__(self):
        super().__init__()
        self.tenant_contexts: list[str] = []

    def set_tenant_context(self, tenant_id: str) -> None:
        self.tenant_contexts.append(tenant_id)


def test_parse_worker_claims_event_persists_artifact_and_marks_event_processed() -> None:
    repository = InMemoryIngestionRepository()
    ingestion = IngestionService(repository)
    result = ingestion.ingest_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice.txt",
        content_type="text/plain",
        raw_bytes=b"Invoice INV-1001\nTotal Due $21.65",
    )
    worker = ParseWorker(
        repository=repository,
        parser=TextParser(parser_version="0.1.0"),
        worker_id="worker_1",
    )

    handled_count = worker.run_once(limit=1)

    assert handled_count == 1
    assert repository.outbox_events[0].status == "processed"
    artifact = repository.get_parse_artifact(result.document_version_id)
    assert artifact is not None
    assert artifact.document_version_id == result.document_version_id
    assert artifact.parser_name == "text"
    assert artifact.parser_version == "0.1.0"
    assert artifact.blocks[0].text == "Invoice INV-1001\nTotal Due $21.65"


def test_parse_worker_sets_event_tenant_context_before_processing() -> None:
    repository = ContextTrackingRepository()
    ingestion = IngestionService(repository)
    ingestion.ingest_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice.txt",
        content_type="text/plain",
        raw_bytes=b"Invoice INV-1001\nTotal Due $21.65",
    )
    worker = ParseWorker(
        repository=repository,
        parser=TextParser(parser_version="0.1.0"),
        worker_id="worker_1",
    )

    worker.run_once(limit=1)

    assert repository.tenant_contexts == ["tenant_a"]


def test_parse_worker_ignores_when_no_pending_parse_events_exist() -> None:
    repository = InMemoryIngestionRepository()
    worker = ParseWorker(
        repository=repository,
        parser=TextParser(parser_version="0.1.0"),
        worker_id="worker_1",
    )

    handled_count = worker.run_once(limit=1)

    assert handled_count == 0
    assert repository.outbox_events == []


def test_parse_worker_marks_unsupported_event_type_as_failed() -> None:
    repository = InMemoryIngestionRepository()
    repository.outbox_events.append(
        OutboxEvent(
            id="event_unknown_type",
            tenant_id="tenant_a",
            event_type="unknown_event",
            aggregate_id="aggregate_1",
            idempotency_key="unknown_event:aggregate_1",
            payload={},
            created_at=datetime.now(UTC),
        )
    )
    worker = ParseWorker(
        repository=repository,
        parser=TextParser(parser_version="0.1.0"),
        worker_id="worker_1",
    )

    handled_count = worker.run_once(limit=1)

    assert handled_count == 1
    assert repository.outbox_events[0].status == "failed"
    assert repository.outbox_events[0].last_error == "unsupported event type: unknown_event"


def test_parse_worker_marks_missing_document_id_payload_as_failed() -> None:
    repository = InMemoryIngestionRepository()
    repository.outbox_events.append(
        OutboxEvent(
            id="event_missing_payload_doc_id",
            tenant_id="tenant_a",
            event_type="parse_document",
            aggregate_id="aggregate_1",
            idempotency_key="parse_document:aggregate_1",
            payload={},
            created_at=datetime.now(UTC),
        )
    )
    worker = ParseWorker(
        repository=repository,
        parser=TextParser(parser_version="0.1.0"),
        worker_id="worker_1",
    )

    handled_count = worker.run_once(limit=1)

    assert handled_count == 1
    assert repository.outbox_events[0].status == "failed"
    assert repository.outbox_events[0].last_error == "missing document_version_id in event payload"


def test_parse_worker_marks_missing_document_event_as_failed() -> None:
    repository = InMemoryIngestionRepository()
    repository.outbox_events.append(
        OutboxEvent(
            id="event_missing_doc",
            tenant_id="tenant_a",
            event_type="parse_document",
            aggregate_id="missing-docv",
            idempotency_key="parse_document:missing-docv",
            payload={"document_version_id": "missing-docv"},
            created_at=datetime.now(UTC),
        )
    )
    worker = ParseWorker(
        repository=repository,
        parser=TextParser(parser_version="0.1.0"),
        worker_id="worker_1",
    )

    handled_count = worker.run_once(limit=1)

    assert handled_count == 1
    assert repository.outbox_events[0].status == "failed"
    assert repository.outbox_events[0].last_error == "document version not found: missing-docv"


def test_parse_worker_marks_malformed_pdf_as_failed() -> None:
    repository = InMemoryIngestionRepository()
    ingestion = IngestionService(repository)
    result = ingestion.ingest_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="broken.pdf",
        content_type="application/pdf",
        raw_bytes=b"%PDF-1.4\nnot really a valid pdf",
    )
    worker = ParseWorker(
        repository=repository,
        parser=TextParser(parser_version="0.1.0"),
        worker_id="worker_1",
    )

    handled_count = worker.run_once(limit=1)

    assert handled_count == 1
    assert repository.outbox_events[0].status == "failed"
    assert repository.outbox_events[0].last_error
    assert repository.get_parse_artifact(result.document_version_id) is None
