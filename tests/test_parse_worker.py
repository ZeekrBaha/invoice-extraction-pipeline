from evidence_extraction_pipeline.ingestion import InMemoryIngestionRepository, IngestionService
from evidence_extraction_pipeline.parsing import TextParser
from evidence_extraction_pipeline.workers.parse_worker import ParseWorker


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

    processed_count = worker.run_once(limit=1)

    assert processed_count == 1
    assert repository.outbox_events[0].status == "processed"
    artifact = repository.get_parse_artifact(result.document_version_id)
    assert artifact is not None
    assert artifact.document_version_id == result.document_version_id
    assert artifact.parser_name == "text"
    assert artifact.parser_version == "0.1.0"
    assert artifact.blocks[0].text == "Invoice INV-1001\nTotal Due $21.65"


def test_parse_worker_ignores_when_no_pending_parse_events_exist() -> None:
    repository = InMemoryIngestionRepository()
    worker = ParseWorker(
        repository=repository,
        parser=TextParser(parser_version="0.1.0"),
        worker_id="worker_1",
    )

    processed_count = worker.run_once(limit=1)

    assert processed_count == 0
    assert repository.outbox_events == []
