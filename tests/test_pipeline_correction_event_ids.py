"""Slice 42: ExtractedField.correction_event_ids surfaced on /pipeline/runs/{id}."""
from evidence_extraction_pipeline.provenance import (
    Confidence,
    ExtractedField,
    FieldSource,
    ModelMetadata,
)


def _make_field(**kwargs) -> ExtractedField:
    defaults = dict(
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
        model=ModelMetadata(
            extract_model="gpt-4.1-mini",
            prompt_hash="sha256:abc",
        ),
        confidence=Confidence(raw=0.9, calibrated=0.9, features={}),
        validation_failures=[],
        route_status="auto_accepted",
        needs_review_reason=None,
    )
    return ExtractedField(**{**defaults, **kwargs})


def test_correction_event_ids_defaults_empty():
    field = _make_field()
    assert field.correction_event_ids == []


def test_correction_event_ids_can_be_set():
    field = _make_field(correction_event_ids=["evt-1", "evt-2"])
    assert len(field.correction_event_ids) == 2
    assert "evt-1" in field.correction_event_ids


def test_correction_event_ids_in_run_status_response():
    from fastapi.testclient import TestClient
    from evidence_extraction_pipeline.app import create_app

    app = create_app()
    client = TestClient(app)

    resp = client.post("/pipeline/text", json={
        "tenant_id": "tenant_a",
        "uploaded_by": "user_1",
        "filename": "inv.txt",
        "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
    })
    assert resp.status_code == 202
    run_id = resp.json()["extraction_run_id"]

    status_resp = client.get(f"/pipeline/runs/{run_id}")
    assert status_resp.status_code == 200
    fields = status_resp.json()["fields"]
    assert len(fields) >= 1
    for f in fields:
        assert "correction_event_ids" in f


def test_review_edit_adds_correction_event_id_to_run_status():
    from fastapi.testclient import TestClient
    from evidence_extraction_pipeline.app import create_app
    from evidence_extraction_pipeline.pipeline import PipelineService

    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))

    created = client.post("/pipeline/text", json={
        "tenant_id": "tenant_a",
        "uploaded_by": "user_1",
        "filename": "inv.txt",
        "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $99.00",
    }).json()
    correction = client.post(
        f"/review/{created['extraction_run_id']}/fields/invoice.total/edit",
        json={
            "tenant_id": "tenant_a",
            "reviewer_id": "reviewer_1",
            "corrected_value": {"amount": 21.65, "currency": "USD"},
            "reason_code": "wrong_field",
        },
    ).json()

    status_resp = client.get(f"/pipeline/runs/{created['extraction_run_id']}")

    assert status_resp.status_code == 200
    total = next(
        f for f in status_resp.json()["fields"]
        if f["field_path"] == "invoice.total"
    )
    assert total["correction_event_ids"] == [correction["correction_event_id"]]
