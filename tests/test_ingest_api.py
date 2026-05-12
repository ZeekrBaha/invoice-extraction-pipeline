from fastapi.testclient import TestClient

from evidence_extraction_pipeline.app import create_app
from evidence_extraction_pipeline.ingestion import InMemoryIngestionRepository


def test_post_ingest_upload_returns_accepted_document_version_and_outbox_event() -> None:
    repository = InMemoryIngestionRepository()
    client = TestClient(create_app(ingestion_repository=repository))

    response = client.post(
        "/ingest",
        data={"tenant_id": "tenant_a", "uploaded_by": "user_1"},
        files={"file": ("invoice.pdf", b"%PDF-1.4\nfixture invoice bytes", "application/pdf")},
    )

    assert response.status_code == 202
    body = response.json()
    assert body["created"] is True
    assert body["document_version_id"]
    assert len(body["file_sha256"]) == 64
    assert repository.document_version_count() == 1
    assert repository.outbox_event_count() == 1


def test_post_ingest_upload_is_idempotent_for_same_tenant_and_bytes() -> None:
    repository = InMemoryIngestionRepository()
    client = TestClient(create_app(ingestion_repository=repository))
    files = {"file": ("invoice.pdf", b"%PDF-1.4\nfixture invoice bytes", "application/pdf")}

    first = client.post(
        "/ingest",
        data={"tenant_id": "tenant_a", "uploaded_by": "user_1"},
        files=files,
    )
    second = client.post(
        "/ingest",
        data={"tenant_id": "tenant_a", "uploaded_by": "user_1"},
        files={"file": ("copy.pdf", b"%PDF-1.4\nfixture invoice bytes", "application/pdf")},
    )

    assert first.status_code == 202
    assert second.status_code == 202
    assert second.json()["created"] is False
    assert second.json()["document_version_id"] == first.json()["document_version_id"]
    assert repository.document_version_count() == 1
    assert repository.outbox_event_count() == 1


def test_post_ingest_rejects_pdf_with_invalid_signature() -> None:
    repository = InMemoryIngestionRepository()
    client = TestClient(create_app(ingestion_repository=repository))

    response = client.post(
        "/ingest",
        data={"tenant_id": "tenant_a", "uploaded_by": "user_1"},
        files={"file": ("invoice.pdf", b"not a pdf", "application/pdf")},
    )

    assert response.status_code == 400
    assert "PDF signature" in response.json()["detail"]
    assert repository.document_version_count() == 0
