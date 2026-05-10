from fastapi.testclient import TestClient

from evidence_extraction_pipeline.app import create_app
from evidence_extraction_pipeline.pipeline import PipelineService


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
    assert body["extracted_field_count"] == 1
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
    assert body["extracted_field_count"] == 1
    assert body["review_queue_item_id"]
