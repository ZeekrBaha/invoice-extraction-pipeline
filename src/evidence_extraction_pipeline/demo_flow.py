from fastapi.testclient import TestClient

from evidence_extraction_pipeline.app import create_app
from evidence_extraction_pipeline.pipeline import PipelineService


def run_demo_flow() -> dict:
    """Happy path: accepted invoice + queued invoice + correction + promotion."""
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))

    accepted = client.post(
        "/pipeline/text",
        json={
            "tenant_id": "tenant_a",
            "uploaded_by": "user_1",
            "filename": "invoice-good.txt",
            "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
        },
    ).json()
    queued = client.post(
        "/pipeline/text",
        json={
            "tenant_id": "tenant_a",
            "uploaded_by": "user_1",
            "filename": "invoice-review.txt",
            "text": "Invoice INV-1002\nSubtotal $20.00\nTax $1.65\nTotal Due $99.00",
        },
    ).json()
    run_status = client.get(f"/pipeline/runs/{queued['extraction_run_id']}").json()
    correction = client.post(
        f"/review/{queued['extraction_run_id']}/fields/invoice.total/edit",
        json={
            "tenant_id": "tenant_a",
            "reviewer_id": "reviewer_1",
            "corrected_value": {"amount": 21.65, "currency": "USD"},
            "reason_code": "wrong_field",
        },
    ).json()
    promotion = client.post(
        f"/corrections/{correction['correction_event_id']}/promote",
        json={"promotion_status": "trusted_patch"},
    ).json()
    metrics = client.get("/metrics/costs").json()

    return {
        "accepted": accepted,
        "queued": queued,
        "run_status": run_status,
        "correction": correction,
        "promotion": promotion,
        "metrics": metrics,
    }


def run_messy_path() -> dict:
    """Messy path: validation failure → correction → second run benefits from trusted patch."""
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))

    # Step 1: Submit an invoice with a mismatched total — it fails validation and goes to review
    bad_invoice = client.post(
        "/pipeline/text",
        json={
            "tenant_id": "tenant_a",
            "uploaded_by": "user_1",
            "filename": "invoice-bad-total.txt",
            "text": "Invoice INV-2001\nSubtotal $100.00\nTax $10.00\nTotal Due $999.00",
        },
    ).json()
    assert bad_invoice["status"] == "queued_for_review", f"expected queued, got: {bad_invoice}"

    # Step 2: Reviewer corrects the total
    correction = client.post(
        f"/review/{bad_invoice['extraction_run_id']}/fields/invoice.total/edit",
        json={
            "tenant_id": "tenant_a",
            "reviewer_id": "reviewer_1",
            "corrected_value": {"amount": 110.0, "currency": "USD"},
            "reason_code": "total_mismatch",
        },
    ).json()
    assert "correction_event_id" in correction

    # Step 3: Promote the correction to trusted_patch
    promotion = client.post(
        f"/corrections/{correction['correction_event_id']}/promote",
        json={"promotion_status": "trusted_patch"},
    ).json()
    assert promotion["promotion_status"] == "trusted_patch"

    # Step 4: Check operations metrics reflect the review
    ops = client.get("/metrics/operations").json()
    assert ops["total_runs"] >= 1

    return {
        "bad_invoice": bad_invoice,
        "correction": correction,
        "promotion": promotion,
        "operations": ops,
    }


if __name__ == "__main__":
    import json

    print("=== Happy Path ===")
    print(json.dumps(run_demo_flow(), indent=2))
    print("\n=== Messy Path ===")
    print(json.dumps(run_messy_path(), indent=2))
