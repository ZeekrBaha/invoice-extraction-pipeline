from pathlib import Path

from fastapi.testclient import TestClient

from evidence_extraction_pipeline.app import create_app
from evidence_extraction_pipeline.parsing import ParseArtifact, TextBlock
from evidence_extraction_pipeline.pipeline import PipelineService

FIXTURES = Path(__file__).parent / "fixtures"


class FakePdfParser:
    parser_name = "fake-pdf"
    parser_version = "test-pdf-parser"

    def __init__(self) -> None:
        self.calls: list[bytes] = []

    def parse(self, *, document_version_id: str, pdf_bytes: bytes) -> ParseArtifact:
        self.calls.append(pdf_bytes)
        return ParseArtifact(
            document_version_id=document_version_id,
            parser_name=self.parser_name,
            parser_version=self.parser_version,
            page_count=1,
            ocr_used=False,
            blocks=[
                TextBlock(
                    block_id="p1-b1",
                    page_number=1,
                    text="Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
                    char_start=0,
                    char_end=64,
                    reading_order=1,
                )
            ],
        )


def test_post_pipeline_text_returns_accepted_for_valid_invoice() -> None:
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))

    response = client.post(
        "/pipeline/text",
        json={
            "tenant_id": "tenant_a",
            "uploaded_by": "user_1",
            "filename": "invoice.txt",
            "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
        },
    )

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "accepted"
    assert body["document_version_id"]
    assert body["extraction_run_id"]
    assert body["extracted_field_count"] >= 1
    assert body["review_queue_item_id"] is None


def test_post_pipeline_text_returns_queued_for_review_for_invalid_invoice() -> None:
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))

    response = client.post(
        "/pipeline/text",
        json={
            "tenant_id": "tenant_a",
            "uploaded_by": "user_1",
            "filename": "invoice.txt",
            "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $99.00",
        },
    )

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "queued_for_review"
    assert body["document_version_id"]
    assert body["extraction_run_id"]
    assert body["extracted_field_count"] >= 1
    assert body["review_queue_item_id"]


def test_post_pipeline_text_rejects_empty_text() -> None:
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))

    response = client.post(
        "/pipeline/text",
        json={
            "tenant_id": "tenant_a",
            "uploaded_by": "user_1",
            "filename": "invoice.txt",
            "text": "   ",
        },
    )

    assert response.status_code == 422


def test_post_pipeline_pdf_uses_configured_pdf_parser() -> None:
    service = PipelineService()
    fake_pdf_parser = FakePdfParser()
    service.pdf_parser = fake_pdf_parser
    client = TestClient(create_app(pipeline_service=service))

    response = client.post(
        "/pipeline/pdf",
        data={"tenant_id": "tenant_a", "uploaded_by": "user_1"},
        files={"file": ("invoice.pdf", b"%PDF-1.4\nfake", "application/pdf")},
    )

    assert response.status_code == 202
    body = response.json()
    artifact = service.repository.get_parse_artifact(body["document_version_id"])
    assert artifact is not None
    assert artifact.parser_name == "fake-pdf"
    assert fake_pdf_parser.calls == [b"%PDF-1.4\nfake"]


def test_post_pipeline_pdf_rejects_invalid_pdf_signature() -> None:
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))

    response = client.post(
        "/pipeline/pdf",
        data={"tenant_id": "tenant_a", "uploaded_by": "user_1"},
        files={"file": ("invoice.pdf", b"not a pdf", "application/pdf")},
    )

    assert response.status_code == 400
    assert "PDF signature" in response.json()["detail"]


def test_pdf_ingest_does_not_block_following_text_pipeline_run() -> None:
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))

    ingest_response = client.post(
        "/ingest",
        data={"tenant_id": "tenant_a", "uploaded_by": "user_1"},
        files={
            "file": (
                "born_digital.pdf",
                (FIXTURES / "born_digital.pdf").read_bytes(),
                "application/pdf",
            )
        },
    )
    assert ingest_response.status_code == 202

    response = client.post(
        "/pipeline/text",
        json={
            "tenant_id": "tenant_a",
            "uploaded_by": "user_1",
            "filename": "invoice.txt",
            "text": "Invoice INV-1002\nSubtotal $49.99\nTax $4.00\nTotal Due $99.99",
        },
    )

    assert response.status_code == 202
    assert response.json()["status"] == "queued_for_review"
