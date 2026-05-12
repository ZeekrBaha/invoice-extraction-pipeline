from fastapi.testclient import TestClient

from evidence_extraction_pipeline.app import create_app
from evidence_extraction_pipeline.pipeline import PipelineService


def test_post_review_edit_creates_correction_event_without_overwriting_field() -> None:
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

    response = client.post(
        f"/review/{created['extraction_run_id']}/fields/invoice.total/edit",
        json={
            "tenant_id": "tenant_a",
            "reviewer_id": "reviewer_1",
            "corrected_value": {"amount": 21.65, "currency": "USD"},
            "reason_code": "wrong_field",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["field_path"] == "invoice.total"
    assert body["original_value"] == {"amount": 99.0, "currency": "USD"}
    assert body["corrected_value"] == {"amount": 21.65, "currency": "USD"}
    assert body["promotion_status"] == "quarantined"
    assert body["correction_event_id"]
    assert service.correction_ledger.events[0].id == body["correction_event_id"]
    persisted_event = service.repository.get_correction_event(body["correction_event_id"])
    assert persisted_event is not None
    assert persisted_event.corrected_value == {"amount": 21.65, "currency": "USD"}
    original_field = service.repository.get_extracted_fields(created["extraction_run_id"])[0]
    assert original_field.value_normalized == {"amount": 99.0, "currency": "USD"}


def test_post_review_edit_returns_404_for_unknown_field_path() -> None:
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

    response = client.post(
        f"/review/{created['extraction_run_id']}/fields/invoice.missing/edit",
        json={
            "tenant_id": "tenant_a",
            "reviewer_id": "reviewer_1",
            "corrected_value": {"amount": 21.65, "currency": "USD"},
            "reason_code": "wrong_field",
        },
    )

    assert response.status_code == 404


def test_post_review_edit_returns_400_for_unchanged_value() -> None:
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

    response = client.post(
        f"/review/{created['extraction_run_id']}/fields/invoice.total/edit",
        json={
            "tenant_id": "tenant_a",
            "reviewer_id": "reviewer_1",
            "corrected_value": {"amount": 99.0, "currency": "USD"},
            "reason_code": "wrong_field",
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "corrected value must differ from original value"
