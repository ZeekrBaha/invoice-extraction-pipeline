"""Slice 59: DELETE /documents/{document_version_id} cascading deletion."""
from fastapi.testclient import TestClient
from evidence_extraction_pipeline.app import create_app
from evidence_extraction_pipeline.pipeline import PipelineService


def test_delete_document_returns_204():
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))

    resp = client.post("/pipeline/text", json={
        "tenant_id": "tenant_a",
        "uploaded_by": "user_1",
        "filename": "inv.txt",
        "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
    })
    doc_version_id = resp.json()["document_version_id"]

    delete_resp = client.delete(f"/documents/{doc_version_id}")
    assert delete_resp.status_code == 204


def test_delete_document_makes_run_status_unavailable():
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))

    resp = client.post("/pipeline/text", json={
        "tenant_id": "tenant_a",
        "uploaded_by": "user_1",
        "filename": "inv.txt",
        "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
    })
    body = resp.json()
    doc_version_id = body["document_version_id"]
    run_id = body["extraction_run_id"]

    client.delete(f"/documents/{doc_version_id}")

    status_resp = client.get(f"/pipeline/runs/{run_id}")
    assert status_resp.status_code == 404


def test_delete_nonexistent_document_returns_404():
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))
    resp = client.delete("/documents/nonexistent-docv-id")
    assert resp.status_code == 404
