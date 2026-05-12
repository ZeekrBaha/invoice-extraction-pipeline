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


def test_delete_document_cascades_persisted_review_queue_and_corrections():
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))

    resp = client.post("/pipeline/text", json={
        "tenant_id": "tenant_a",
        "uploaded_by": "user_1",
        "filename": "inv.txt",
        "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $99.00",
    })
    body = resp.json()
    doc_version_id = body["document_version_id"]
    run_id = body["extraction_run_id"]
    review_item_id = body["review_queue_item_id"]
    edit_resp = client.post(f"/review/{run_id}/fields/invoice.total/edit", json={
        "tenant_id": "tenant_a",
        "reviewer_id": "user_1",
        "corrected_value": {"amount": 21.65, "currency": "USD"},
        "reason_code": "wrong_field",
    })
    event_id = edit_resp.json()["correction_event_id"]

    client.delete(f"/documents/{doc_version_id}")

    assert service.repository.get_extraction_run(run_id) is None
    assert service.repository.get_extracted_fields(run_id) == []
    assert service.repository.list_review_queue_items(tenant_id="tenant_a") == []
    assert service.repository.get_correction_event(event_id) is None
    assert review_item_id not in service.repository.review_queue_items_by_id
    assert all(event.id != event_id for event in service.correction_ledger.events)


def test_delete_nonexistent_document_returns_404():
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))
    resp = client.delete("/documents/nonexistent-docv-id")
    assert resp.status_code == 404
