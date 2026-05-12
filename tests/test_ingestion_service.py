import pytest
import fitz

from evidence_extraction_pipeline.ingestion import (
    InMemoryIngestionRepository,
    IngestionRejected,
    IngestionService,
)


def test_identical_upload_bytes_return_same_document_version_and_single_outbox_event() -> None:
    repository = InMemoryIngestionRepository()
    service = IngestionService(repository)
    raw_bytes = b"%PDF-1.4\nfixture invoice bytes"

    first = service.ingest_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice.pdf",
        content_type="application/pdf",
        raw_bytes=raw_bytes,
    )
    second = service.ingest_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="copy.pdf",
        content_type="application/pdf",
        raw_bytes=raw_bytes,
    )

    assert second.document_version_id == first.document_version_id
    assert second.created is False
    assert repository.document_version_count() == 1
    assert repository.outbox_event_count() == 1
    assert repository.outbox_events[0].event_type == "parse_document"
    assert repository.outbox_events[0].aggregate_id == first.document_version_id


def test_same_upload_bytes_are_distinct_across_tenants() -> None:
    repository = InMemoryIngestionRepository()
    service = IngestionService(repository)
    raw_bytes = b"%PDF-1.4\nfixture invoice bytes"

    tenant_a = service.ingest_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice.pdf",
        content_type="application/pdf",
        raw_bytes=raw_bytes,
    )
    tenant_b = service.ingest_upload(
        tenant_id="tenant_b",
        uploaded_by="user_2",
        filename="invoice.pdf",
        content_type="application/pdf",
        raw_bytes=raw_bytes,
    )

    assert tenant_a.document_version_id != tenant_b.document_version_id
    assert repository.document_version_count() == 2
    assert repository.outbox_event_count() == 2


def test_empty_upload_is_rejected() -> None:
    service = IngestionService(InMemoryIngestionRepository())

    with pytest.raises(IngestionRejected, match="empty"):
        service.ingest_upload(
            tenant_id="tenant_a",
            uploaded_by="user_1",
            filename="empty.txt",
            content_type="text/plain",
            raw_bytes=b"",
        )


def test_pdf_content_type_requires_pdf_signature() -> None:
    service = IngestionService(InMemoryIngestionRepository())

    with pytest.raises(IngestionRejected, match="PDF signature"):
        service.ingest_upload(
            tenant_id="tenant_a",
            uploaded_by="user_1",
            filename="invoice.pdf",
            content_type="application/pdf",
            raw_bytes=b"not a pdf",
        )


def test_upload_size_limit_is_enforced() -> None:
    service = IngestionService(InMemoryIngestionRepository(), max_upload_bytes=4)

    with pytest.raises(IngestionRejected, match="too large"):
        service.ingest_upload(
            tenant_id="tenant_a",
            uploaded_by="user_1",
            filename="invoice.txt",
            content_type="text/plain",
            raw_bytes=b"12345",
        )


def test_pdf_page_limit_is_enforced_for_valid_pdfs() -> None:
    doc = fitz.open()
    doc.new_page()
    doc.new_page()
    pdf_bytes = doc.tobytes()
    doc.close()
    service = IngestionService(InMemoryIngestionRepository(), max_pdf_pages=1)

    with pytest.raises(IngestionRejected, match="too many pages"):
        service.ingest_upload(
            tenant_id="tenant_a",
            uploaded_by="user_1",
            filename="invoice.pdf",
            content_type="application/pdf",
            raw_bytes=pdf_bytes,
        )
