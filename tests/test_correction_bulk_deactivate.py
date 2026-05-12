"""Slice 51: bulk_deactivate and admin endpoint."""
from fastapi.testclient import TestClient
from evidence_extraction_pipeline.corrections import CorrectionLedger
from evidence_extraction_pipeline.provenance import (
    Confidence,
    ExtractedField,
    FieldSource,
    ModelMetadata,
)
from evidence_extraction_pipeline.app import create_app
from evidence_extraction_pipeline.pipeline import PipelineService


def _make_field() -> ExtractedField:
    return ExtractedField(
        field_path="invoice.total",
        value_raw="$21.65",
        value_normalized={"amount": 21.65, "currency": "USD"},
        schema_type="invoice",
        schema_version="1.0.0",
        source=FieldSource(
            document_version_id="docv_1",
            parse_artifact_id="parse_1",
            page_number=1,
            block_id="p1-b1",
            char_start=0,
            char_end=5,
            quote="Total",
        ),
        model=ModelMetadata(extract_model="gpt-4.1-mini", prompt_hash="sha256:abc"),
        confidence=Confidence(raw=0.9, calibrated=0.9, features={}),
        validation_failures=[],
        route_status="auto_accepted",
        needs_review_reason=None,
    )


def test_bulk_deactivate_retract_multiple_events():
    ledger = CorrectionLedger()
    field = _make_field()
    e1 = ledger.record_edit(
        tenant_id="tenant_a",
        extracted_field_id="run-1:0:invoice.total",
        extracted_field=field,
        corrected_value={"amount": 22.00, "currency": "USD"},
        reviewer_id="user_1",
        reason_code="typo",
    )
    # Second edit on different field_id so value differs
    e2 = ledger.record_edit(
        tenant_id="tenant_a",
        extracted_field_id="run-2:0:invoice.total",
        extracted_field=_make_field(),
        corrected_value={"amount": 23.00, "currency": "USD"},
        reviewer_id="user_1",
        reason_code="typo",
    )
    retracted = ledger.bulk_deactivate([e1.id, e2.id])
    assert len(retracted) == 2
    assert all(e.promotion_status == "retracted" for e in retracted)


def test_bulk_deactivate_api_endpoint():
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))

    # Create two corrections
    resp = client.post("/pipeline/text", json={
        "tenant_id": "tenant_a",
        "uploaded_by": "user_1",
        "filename": "inv.txt",
        "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
    })
    run_id = resp.json()["extraction_run_id"]

    edit1 = client.post(f"/review/{run_id}/fields/invoice.total/edit", json={
        "tenant_id": "tenant_a",
        "reviewer_id": "user_1",
        "corrected_value": {"amount": 22.00, "currency": "USD"},
        "reason_code": "typo",
    })
    evt1_id = edit1.json()["correction_event_id"]

    deactivate_resp = client.post("/corrections/bulk-deactivate", json={
        "event_ids": [evt1_id],
    })
    assert deactivate_resp.status_code == 200
    body = deactivate_resp.json()
    assert body["retracted_count"] == 1
    persisted = service.repository.get_correction_event(evt1_id)
    assert persisted is not None
    assert persisted.promotion_status == "retracted"


def test_bulk_deactivate_unknown_events_returns_404():
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))

    response = client.post("/corrections/bulk-deactivate", json={
        "event_ids": ["missing-event"],
    })

    assert response.status_code == 404


def test_bulk_deactivate_partial_unknown_events_returns_404_without_silent_success():
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))

    resp = client.post("/pipeline/text", json={
        "tenant_id": "tenant_a",
        "uploaded_by": "user_1",
        "filename": "inv.txt",
        "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
    })
    run_id = resp.json()["extraction_run_id"]
    edit = client.post(f"/review/{run_id}/fields/invoice.total/edit", json={
        "tenant_id": "tenant_a",
        "reviewer_id": "user_1",
        "corrected_value": {"amount": 22.00, "currency": "USD"},
        "reason_code": "typo",
    })
    evt_id = edit.json()["correction_event_id"]

    response = client.post("/corrections/bulk-deactivate", json={
        "event_ids": [evt_id, "missing-event"],
    })

    assert response.status_code == 404
    assert response.json()["detail"] == "correction events not found: missing-event"
    persisted = service.repository.get_correction_event(evt_id)
    assert persisted is not None
    assert persisted.promotion_status == "quarantined"
