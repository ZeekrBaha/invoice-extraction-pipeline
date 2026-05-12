from evidence_extraction_pipeline.extraction.stub_invoice_extractor import StubInvoiceExtractor
from evidence_extraction_pipeline.ingestion import InMemoryIngestionRepository, IngestionService
from evidence_extraction_pipeline.parsing import TextParser
from evidence_extraction_pipeline.review_queue import ReviewQueueService
from evidence_extraction_pipeline.workers.extraction_worker import ExtractionWorker
from evidence_extraction_pipeline.workers.parse_worker import ParseWorker


class ContextTrackingRepository(InMemoryIngestionRepository):
    def __init__(self):
        super().__init__()
        self.tenant_contexts: list[str] = []

    def set_tenant_context(self, tenant_id: str) -> None:
        self.tenant_contexts.append(tenant_id)


def test_extraction_worker_persists_auto_accepted_fields_without_review_item() -> None:
    repository = InMemoryIngestionRepository()
    ingestion = IngestionService(repository)
    ingest_result = ingestion.ingest_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice.txt",
        content_type="text/plain",
        raw_bytes=b"Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
    )
    ParseWorker(
        repository=repository,
        parser=TextParser(parser_version="0.1.0"),
        worker_id="parse_worker_1",
    ).run_once(limit=1)
    review_queue = ReviewQueueService()
    worker = ExtractionWorker(
        repository=repository,
        extractor=StubInvoiceExtractor(
            extract_model="stub-invoice-extractor",
            prompt_hash="sha256:stub123",
        ),
        review_queue=review_queue,
    )

    extracted_count = worker.extract_document(
        tenant_id="tenant_a",
        extraction_run_id="run_123",
        document_version_id=ingest_result.document_version_id,
    )

    assert extracted_count >= 1
    fields = repository.get_extracted_fields("run_123")
    assert len(fields) >= 1
    total_fields = [f for f in fields if f.field_path == "invoice.total"]
    assert total_fields[0].route_status == "auto_accepted"
    run = repository.get_extraction_run("run_123")
    assert run is not None
    assert run.tenant_id == "tenant_a"
    assert run.document_version_id == ingest_result.document_version_id
    assert run.schema_type == "invoice"
    assert run.schema_version == "1.0.0"
    assert run.extract_model == "stub-invoice-extractor"
    assert run.prompt_hash == "sha256:stub123"
    assert review_queue.items == []


def test_extraction_worker_enqueues_review_item_for_needs_review_field() -> None:
    repository = InMemoryIngestionRepository()
    ingestion = IngestionService(repository)
    ingest_result = ingestion.ingest_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice.txt",
        content_type="text/plain",
        raw_bytes=b"Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $99.00",
    )
    ParseWorker(
        repository=repository,
        parser=TextParser(parser_version="0.1.0"),
        worker_id="parse_worker_1",
    ).run_once(limit=1)
    review_queue = ReviewQueueService()
    worker = ExtractionWorker(
        repository=repository,
        extractor=StubInvoiceExtractor(
            extract_model="stub-invoice-extractor",
            prompt_hash="sha256:stub123",
        ),
        review_queue=review_queue,
    )

    extracted_count = worker.extract_document(
        tenant_id="tenant_a",
        extraction_run_id="run_123",
        document_version_id=ingest_result.document_version_id,
    )

    assert extracted_count >= 1
    fields = repository.get_extracted_fields("run_123")
    total_fields = [f for f in fields if f.field_path == "invoice.total"]
    assert total_fields[0].route_status == "needs_review"
    assert len(review_queue.items) >= 1
    assert review_queue.items[0].field_paths == ["invoice.total"]
    assert review_queue.items[0].needs_review_reasons == {
        "invoice.total": "validation failed",
    }
    persisted_items = repository.list_review_queue_items(tenant_id="tenant_a")
    assert len(persisted_items) == 1
    assert persisted_items[0].id == review_queue.items[0].id
    assert persisted_items[0].extraction_run_id == "run_123"


def test_extraction_worker_sets_tenant_context_before_processing() -> None:
    repository = ContextTrackingRepository()
    ingestion = IngestionService(repository)
    ingest_result = ingestion.ingest_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice.txt",
        content_type="text/plain",
        raw_bytes=b"Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
    )
    ParseWorker(
        repository=repository,
        parser=TextParser(parser_version="0.1.0"),
        worker_id="parse_worker_1",
    ).run_once(limit=1)
    repository.tenant_contexts.clear()
    worker = ExtractionWorker(
        repository=repository,
        extractor=StubInvoiceExtractor(
            extract_model="stub-invoice-extractor",
            prompt_hash="sha256:stub123",
        ),
        review_queue=ReviewQueueService(),
    )

    worker.extract_document(
        tenant_id="tenant_a",
        extraction_run_id="run_123",
        document_version_id=ingest_result.document_version_id,
    )

    assert repository.tenant_contexts[0] == "tenant_a"
