from dataclasses import replace
from datetime import UTC, datetime, timedelta

from evidence_extraction_pipeline.ingestion import InMemoryIngestionRepository, IngestionService


def test_claim_pending_outbox_event_marks_it_processing_and_prevents_double_claim() -> None:
    repository = InMemoryIngestionRepository()
    service = IngestionService(repository)
    service.ingest_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice.pdf",
        content_type="application/pdf",
        raw_bytes=b"%PDF-1.4\nfixture invoice bytes",
    )

    claimed = repository.claim_pending_outbox_events(worker_id="worker_1", limit=1)
    claimed_again = repository.claim_pending_outbox_events(worker_id="worker_2", limit=1)

    assert len(claimed) == 1
    assert claimed[0].status == "processing"
    assert claimed[0].locked_by == "worker_1"
    assert claimed[0].attempt_count == 1
    assert claimed_again == []
    assert repository.outbox_events[0].status == "processing"
    assert repository.outbox_events[0].locked_until is not None


def test_mark_outbox_event_processed_removes_it_from_pending_work() -> None:
    repository = InMemoryIngestionRepository()
    service = IngestionService(repository)
    service.ingest_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice.pdf",
        content_type="application/pdf",
        raw_bytes=b"%PDF-1.4\nfixture invoice bytes",
    )
    claimed = repository.claim_pending_outbox_events(worker_id="worker_1", limit=1)

    repository.mark_outbox_event_processed(claimed[0].id)

    assert repository.outbox_events[0].status == "processed"
    assert repository.outbox_events[0].locked_by is None
    assert repository.outbox_events[0].locked_at is None
    assert repository.outbox_events[0].locked_until is None
    assert repository.claim_pending_outbox_events(worker_id="worker_2", limit=1) == []


def test_mark_outbox_event_failed_sets_terminal_status_and_error() -> None:
    repository = InMemoryIngestionRepository()
    service = IngestionService(repository)
    service.ingest_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice.pdf",
        content_type="application/pdf",
        raw_bytes=b"%PDF-1.4\nfixture invoice bytes",
    )
    claimed = repository.claim_pending_outbox_events(worker_id="worker_1", limit=1)

    repository.mark_outbox_event_failed(claimed[0].id, "parse error")

    assert repository.outbox_events[0].status == "failed"
    assert repository.outbox_events[0].last_error == "parse error"
    assert repository.outbox_events[0].locked_by is None
    assert repository.outbox_events[0].locked_at is None
    assert repository.outbox_events[0].locked_until is None
    assert repository.claim_pending_outbox_events(worker_id="worker_2", limit=1) == []


def test_claim_pending_outbox_reclaims_expired_processing_event() -> None:
    repository = InMemoryIngestionRepository()
    service = IngestionService(repository)
    service.ingest_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice.pdf",
        content_type="application/pdf",
        raw_bytes=b"%PDF-1.4\nfixture invoice bytes",
    )
    first_claim = repository.claim_pending_outbox_events(worker_id="worker_1", limit=1)[0]
    repository.outbox_events[0] = replace(
        repository.outbox_events[0],
        locked_until=datetime.now(UTC) - timedelta(seconds=1),
    )

    reclaimed = repository.claim_pending_outbox_events(worker_id="worker_2", limit=1)

    assert len(reclaimed) == 1
    assert reclaimed[0].id == first_claim.id
    assert reclaimed[0].locked_by == "worker_2"
    assert reclaimed[0].attempt_count == 2


def test_claim_pending_outbox_reclaims_processing_event_without_lock_expiration() -> None:
    repository = InMemoryIngestionRepository()
    service = IngestionService(repository)
    service.ingest_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice.pdf",
        content_type="application/pdf",
        raw_bytes=b"%PDF-1.4\nfixture invoice bytes",
    )
    first_claim = repository.claim_pending_outbox_events(worker_id="worker_1", limit=1)[0]
    repository.outbox_events[0] = replace(
        repository.outbox_events[0],
        locked_until=None,
    )

    reclaimed = repository.claim_pending_outbox_events(worker_id="worker_2", limit=1)

    assert len(reclaimed) == 1
    assert reclaimed[0].id == first_claim.id
    assert reclaimed[0].locked_by == "worker_2"
    assert reclaimed[0].attempt_count == 2
