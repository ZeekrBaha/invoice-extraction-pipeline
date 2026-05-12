from fastapi.testclient import TestClient

from evidence_extraction_pipeline.app import create_app
from evidence_extraction_pipeline.pipeline import PipelineService


def test_get_pipeline_run_returns_extracted_fields_for_accepted_run() -> None:
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))
    created = client.post(
        "/pipeline/text",
        json={
            "tenant_id": "tenant_a",
            "uploaded_by": "user_1",
            "filename": "invoice.txt",
            "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
        },
    ).json()

    response = client.get(f"/pipeline/runs/{created['extraction_run_id']}")

    assert response.status_code == 200
    body = response.json()
    assert body["extraction_run_id"] == created["extraction_run_id"]
    assert body["status"] == "accepted"
    assert body["review_queue_item_id"] is None
    assert len(body["fields"]) >= 1
    total_fields = [f for f in body["fields"] if f["field_path"] == "invoice.total"]
    assert len(total_fields) == 1
    f = total_fields[0]
    assert f["field_path"] == "invoice.total"
    assert f["value_normalized"] == {"amount": 21.65, "currency": "USD"}
    assert f["route_status"] == "auto_accepted"
    assert f["needs_review_reason"] is None
    assert f["correction_event_ids"] == []
    assert f["source"]["quote"] == "Total Due $21.65"
    assert f["confidence"]["calibrated"] == 0.9
    assert f["model"]["provider"] == "stub"


def test_get_pipeline_run_returns_review_status_for_queued_run() -> None:
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))
    created = client.post(
        "/pipeline/text",
        json={
            "tenant_id": "tenant_a",
            "uploaded_by": "user_1",
            "filename": "invoice.txt",
            "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $99.00",
        },
    ).json()

    response = client.get(f"/pipeline/runs/{created['extraction_run_id']}")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "queued_for_review"
    assert body["review_queue_item_id"] == created["review_queue_item_id"]
    total_fields = [f for f in body["fields"] if f["field_path"] == "invoice.total"]
    assert total_fields[0]["route_status"] == "needs_review"
    assert total_fields[0]["needs_review_reason"] == "validation failed"
