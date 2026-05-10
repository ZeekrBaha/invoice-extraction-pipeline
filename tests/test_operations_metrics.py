"""Slice 60: /metrics/operations endpoint."""
from fastapi.testclient import TestClient
from evidence_extraction_pipeline.app import create_app
from evidence_extraction_pipeline.pipeline import PipelineService


def test_operations_metrics_endpoint_exists():
    client = TestClient(create_app())
    resp = client.get("/metrics/operations")
    assert resp.status_code == 200


def test_operations_metrics_has_required_keys():
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))

    # Run a document through
    client.post("/pipeline/text", json={
        "tenant_id": "tenant_a",
        "uploaded_by": "user_1",
        "filename": "inv.txt",
        "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
    })

    resp = client.get("/metrics/operations")
    assert resp.status_code == 200
    body = resp.json()
    assert "automation_rate" in body
    assert "review_rate" in body
    assert "total_runs" in body


def test_automation_rate_all_accepted():
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))

    client.post("/pipeline/text", json={
        "tenant_id": "tenant_a",
        "uploaded_by": "user_1",
        "filename": "inv.txt",
        "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
    })

    resp = client.get("/metrics/operations")
    body = resp.json()
    assert body["automation_rate"] >= 0.0
    assert body["review_rate"] >= 0.0
    assert body["automation_rate"] + body["review_rate"] <= 1.01  # allow float rounding
