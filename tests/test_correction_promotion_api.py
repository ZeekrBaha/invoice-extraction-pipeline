from fastapi.testclient import TestClient

from evidence_extraction_pipeline.app import create_app
from evidence_extraction_pipeline.pipeline import PipelineService


def create_quarantined_correction(client: TestClient) -> str:
    created = client.post(
        "/pipeline/text",
        json={
            "tenant_id": "tenant_a",
            "uploaded_by": "user_1",
            "filename": "invoice.txt",
            "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $99.00",
        },
    ).json()
    correction = client.post(
        f"/review/{created['extraction_run_id']}/fields/invoice.total/edit",
        json={
            "tenant_id": "tenant_a",
            "reviewer_id": "reviewer_1",
            "corrected_value": {"amount": 21.65, "currency": "USD"},
            "reason_code": "wrong_field",
        },
    ).json()
    return correction["correction_event_id"]


def test_promote_correction_event_to_trusted_patch() -> None:
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))
    correction_event_id = create_quarantined_correction(client)

    response = client.post(
        f"/corrections/{correction_event_id}/promote",
        json={"promotion_status": "trusted_patch"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["correction_event_id"] == correction_event_id
    assert body["promotion_status"] == "trusted_patch"
    assert service.correction_ledger.events[0].promotion_status == "trusted_patch"
    persisted = service.repository.get_correction_event(correction_event_id)
    assert persisted is not None
    assert persisted.promotion_status == "trusted_patch"


def test_promote_persisted_correction_after_ledger_restart() -> None:
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))
    correction_event_id = create_quarantined_correction(client)
    service.correction_ledger.events.clear()

    response = client.post(
        f"/corrections/{correction_event_id}/promote",
        json={"promotion_status": "trusted_patch"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["correction_event_id"] == correction_event_id
    assert body["promotion_status"] == "trusted_patch"
    persisted = service.repository.get_correction_event(correction_event_id)
    assert persisted is not None
    assert persisted.promotion_status == "trusted_patch"


def test_promote_unknown_correction_event_returns_404() -> None:
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))

    response = client.post(
        "/corrections/missing/promote",
        json={"promotion_status": "trusted_patch"},
    )

    assert response.status_code == 404


def test_promote_invalid_status_returns_422() -> None:
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))
    correction_event_id = create_quarantined_correction(client)

    response = client.post(
        f"/corrections/{correction_event_id}/promote",
        json={"promotion_status": "definitely_not_valid"},
    )

    assert response.status_code == 422
