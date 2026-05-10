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
    assert repository.claim_pending_outbox_events(worker_id="worker_2", limit=1) == []
