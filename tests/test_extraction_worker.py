from evidence_extraction_pipeline.extraction.stub_invoice_extractor import StubInvoiceExtractor
from evidence_extraction_pipeline.ingestion import InMemoryIngestionRepository, IngestionService
from evidence_extraction_pipeline.parsing import TextParser
from evidence_extraction_pipeline.workers.parse_worker import ParseWorker


def test_stub_extraction_worker_creates_provenance_backed_invoice_total_field() -> None:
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
    extractor = StubInvoiceExtractor(
        extract_model="stub-invoice-extractor",
        prompt_hash="sha256:stub123",
    )

    fields = extractor.extract(
        document_version_id=ingest_result.document_version_id,
        parse_artifact=repository.get_parse_artifact(ingest_result.document_version_id),
    )

    assert len(fields) >= 1
    total = fields[0]
    assert total.field_path == "invoice.total"
    assert total.value_raw == "$21.65"
    assert total.value_normalized == {"amount": 21.65, "currency": "USD"}
    assert total.source is not None
    assert total.source.document_version_id == ingest_result.document_version_id
    assert total.source.block_id == "p1-b1"
    assert total.source.quote == "Total Due $21.65"
    assert total.model.extract_model == "stub-invoice-extractor"
    assert total.confidence.calibrated == 0.9
    assert total.route_status == "auto_accepted"
    field_paths = [f.field_path for f in fields]
    assert "invoice.total" in field_paths


def test_stub_extraction_worker_routes_total_mismatch_to_review() -> None:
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
    extractor = StubInvoiceExtractor(
        extract_model="stub-invoice-extractor",
        prompt_hash="sha256:stub123",
    )

    fields = extractor.extract(
        document_version_id=ingest_result.document_version_id,
        parse_artifact=repository.get_parse_artifact(ingest_result.document_version_id),
    )

    assert fields[0].route_status == "needs_review"
    assert fields[0].validation_failures == ["subtotal + tax must equal total"]
    assert fields[0].needs_review_reason == "validation failed"
