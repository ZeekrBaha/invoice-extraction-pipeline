from pathlib import Path

from fastapi.testclient import TestClient

from evidence_extraction_pipeline.app import create_app
from evidence_extraction_pipeline.calibration import compute_judge_disagreement, detect_out_of_distribution
from evidence_extraction_pipeline.pipeline import PipelineService
from evidence_extraction_pipeline.auth import ApiKeyStore

FIXTURES = Path(__file__).parent / "fixtures"


def test_pipeline_pdf_endpoint_extracts_from_pdf() -> None:
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))
    pdf_path = FIXTURES / "born_digital.pdf"
    if not pdf_path.exists():
        return

    response = client.post(
        "/pipeline/pdf",
        data={"tenant_id": "tenant_a", "uploaded_by": "user_1"},
        files={"file": ("born_digital.pdf", pdf_path.read_bytes(), "application/pdf")},
    )

    assert response.status_code == 202
    body = response.json()
    assert "extraction_run_id" in body
    assert "document_version_id" in body
    assert body["extracted_field_count"] >= 2

    status = client.get(f"/pipeline/runs/{body['extraction_run_id']}").json()
    fields = {field["field_path"]: field for field in status["fields"]}
    assert fields["invoice.total"]["value_normalized"] == {"amount": 21.65, "currency": "USD"}
    assert fields["invoice.total"]["source"]["bbox"] is not None
    assert fields["invoice.invoice_number"]["value_normalized"] == "INV-1001"
    assert "invoice.due_date" not in fields


def test_review_queue_listing_endpoint() -> None:
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))

    client.post(
        "/pipeline/text",
        json={
            "tenant_id": "tenant_a",
            "uploaded_by": "user_1",
            "filename": "bad.txt",
            "text": "Invoice INV-1002\nSubtotal $49.99\nTax $4.00\nTotal Due $99.99",
        },
    )

    response = client.get("/review/queue")
    assert response.status_code == 200
    items = response.json()
    assert len(items) >= 1
    assert items[0]["extraction_run_id"]
    assert items[0]["field_paths"]


def test_review_queue_claim_and_release() -> None:
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))

    client.post(
        "/pipeline/text",
        json={
            "tenant_id": "tenant_a",
            "uploaded_by": "user_1",
            "filename": "bad.txt",
            "text": "Invoice INV-1002\nSubtotal $49.99\nTax $4.00\nTotal Due $99.99",
        },
    )

    items = client.get("/review/queue").json()
    item_id = items[0]["id"]

    claim_resp = client.post(
        f"/review/queue/{item_id}/claim",
        json={"reviewer_id": "reviewer_1", "lock_duration_seconds": 300},
    )
    assert claim_resp.status_code == 200
    assert claim_resp.json()["status"] == "locked"
    assert claim_resp.json()["locked_by"] == "reviewer_1"

    release_resp = client.post(
        f"/review/queue/{item_id}/release",
        json={"reviewer_id": "reviewer_1", "lock_duration_seconds": 300},
    )
    assert release_resp.status_code == 200
    assert release_resp.json()["status"] == "pending"


def test_auth_required_when_api_keys_configured() -> None:
    store = ApiKeyStore(key_to_tenant={"test-key": "tenant_a"})
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service, api_key_store=store))

    response = client.get("/health")
    assert response.status_code == 200

    protected = client.get("/metrics/operations")
    assert protected.status_code == 401

    authed = client.get("/metrics/operations", headers={"X-API-Key": "test-key"})
    assert authed.status_code == 200


def test_authenticated_text_pipeline_uses_api_key_tenant_not_request_tenant() -> None:
    store = ApiKeyStore(key_to_tenant={"tenant-a-key": "tenant_a"})
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service, api_key_store=store))

    response = client.post(
        "/pipeline/text",
        headers={"X-API-Key": "tenant-a-key"},
        json={
            "tenant_id": "tenant_b",
            "uploaded_by": "user_1",
            "filename": "invoice.txt",
            "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
        },
    )

    assert response.status_code == 202
    document_id = response.json()["document_version_id"]
    document_version = service.repository.get_document_version_by_id(document_id)
    assert document_version is not None
    assert document_version.tenant_id == "tenant_a"


def test_authenticated_ingest_uses_api_key_tenant_not_form_tenant() -> None:
    store = ApiKeyStore(key_to_tenant={"tenant-a-key": "tenant_a"})
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service, api_key_store=store))

    response = client.post(
        "/ingest",
        headers={"X-API-Key": "tenant-a-key"},
        data={"tenant_id": "tenant_b", "uploaded_by": "user_1"},
        files={"file": ("invoice.txt", b"Invoice INV-1001\nTotal Due $21.65", "text/plain")},
    )

    assert response.status_code == 202
    document_version = service.repository.get_document_version_by_id(
        response.json()["document_version_id"]
    )
    assert document_version is not None
    assert document_version.tenant_id == "tenant_a"


def test_authenticated_run_status_rejects_cross_tenant_access() -> None:
    store = ApiKeyStore(key_to_tenant={"tenant-a-key": "tenant_a", "tenant-b-key": "tenant_b"})
    service = PipelineService()
    open_client = TestClient(create_app(pipeline_service=service))
    authed_client = TestClient(create_app(pipeline_service=service, api_key_store=store))
    created = open_client.post(
        "/pipeline/text",
        json={
            "tenant_id": "tenant_b",
            "uploaded_by": "user_1",
            "filename": "invoice.txt",
            "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
        },
    ).json()

    response = authed_client.get(
        f"/pipeline/runs/{created['extraction_run_id']}",
        headers={"X-API-Key": "tenant-a-key"},
    )

    assert response.status_code == 403


def test_authenticated_review_queue_is_filtered_to_api_key_tenant() -> None:
    store = ApiKeyStore(key_to_tenant={"tenant-a-key": "tenant_a", "tenant-b-key": "tenant_b"})
    service = PipelineService()
    open_client = TestClient(create_app(pipeline_service=service))
    authed_client = TestClient(create_app(pipeline_service=service, api_key_store=store))

    for tenant_id in ("tenant_a", "tenant_b"):
        open_client.post(
            "/pipeline/text",
            json={
                "tenant_id": tenant_id,
                "uploaded_by": "user_1",
                "filename": f"{tenant_id}.txt",
                "text": "Invoice INV-1002\nSubtotal $49.99\nTax $4.00\nTotal Due $99.99",
            },
        )

    response = authed_client.get("/review/queue", headers={"X-API-Key": "tenant-a-key"})

    assert response.status_code == 200
    items = response.json()
    assert items
    assert {item["tenant_id"] for item in items} == {"tenant_a"}


def test_authenticated_review_queue_claim_rejects_cross_tenant_item() -> None:
    store = ApiKeyStore(key_to_tenant={"tenant-a-key": "tenant_a", "tenant-b-key": "tenant_b"})
    service = PipelineService()
    open_client = TestClient(create_app(pipeline_service=service))
    authed_client = TestClient(create_app(pipeline_service=service, api_key_store=store))

    open_client.post(
        "/pipeline/text",
        json={
            "tenant_id": "tenant_b",
            "uploaded_by": "user_1",
            "filename": "tenant_b.txt",
            "text": "Invoice INV-1002\nSubtotal $49.99\nTax $4.00\nTotal Due $99.99",
        },
    )
    item_id = service.repository.list_review_queue_items(tenant_id="tenant_b")[0].id

    response = authed_client.post(
        f"/review/queue/{item_id}/claim",
        headers={"X-API-Key": "tenant-a-key"},
        json={"reviewer_id": "reviewer_1", "lock_duration_seconds": 300},
    )

    assert response.status_code == 403
    item = service.repository.list_review_queue_items(tenant_id="tenant_b")[0]
    assert item.status == "pending"


def test_auth_not_required_when_no_keys() -> None:
    store = ApiKeyStore(key_to_tenant={})
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service, api_key_store=store))

    response = client.get("/metrics/operations")
    assert response.status_code == 200


def test_multi_field_extraction_returns_vendor_and_dates() -> None:
    service = PipelineService()
    result = service.process_text_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice.txt",
        text=(
            "Vendor TestCorp\n"
            "Invoice INV-1001\n"
            "Date 2024-01-15\n"
            "Due 2024-02-15\n"
            "Subtotal $20.00\n"
            "Tax $1.65\n"
            "Total Due $21.65"
        ),
    )

    fields = service.repository.get_extracted_fields(result.extraction_run_id)
    by_path = {field.field_path: field for field in fields}
    assert set(by_path) == {
        "invoice.total",
        "invoice.vendor",
        "invoice.invoice_number",
        "invoice.issue_date",
        "invoice.due_date",
    }
    assert by_path["invoice.total"].value_normalized == {"amount": 21.65, "currency": "USD"}
    assert by_path["invoice.vendor"].value_normalized == "TestCorp"
    assert by_path["invoice.invoice_number"].value_normalized == "INV-1001"
    assert by_path["invoice.issue_date"].value_normalized == "2024-01-15"
    assert by_path["invoice.due_date"].value_normalized == "2024-02-15"
    assert all(field.source is not None for field in by_path.values())


def test_ood_detection_flags_extreme_values() -> None:
    assert detect_out_of_distribution(
        field_path="invoice.total",
        value={"amount": 999999.0, "currency": "USD"},
        historical_values=[{"amount": 50.0}, {"amount": 75.0}, {"amount": 60.0}],
    ) is True

    assert detect_out_of_distribution(
        field_path="invoice.total",
        value={"amount": 55.0, "currency": "USD"},
        historical_values=[{"amount": 50.0}, {"amount": 75.0}, {"amount": 60.0}],
    ) is False


def test_ood_detection_returns_true_for_empty_history() -> None:
    assert detect_out_of_distribution(
        field_path="invoice.total",
        value={"amount": 100.0, "currency": "USD"},
        historical_values=[],
    ) is True


def test_judge_disagreement_computed() -> None:
    assert compute_judge_disagreement(extractor_confidence=0.9, verifier_confidence=0.7) == 0.2
    assert compute_judge_disagreement(extractor_confidence=0.9, verifier_confidence=None) == 0.0
    assert compute_judge_disagreement(extractor_confidence=0.8, verifier_confidence=0.8) == 0.0


def test_trust_score_increases_with_promoted_corrections() -> None:
    from evidence_extraction_pipeline.corrections import CorrectionLedger
    from evidence_extraction_pipeline.provenance import (
        Confidence, ExtractedField, FieldSource, ModelMetadata,
    )

    field = ExtractedField(
        field_path="invoice.total",
        value_raw="$99.00",
        value_normalized={"amount": 99.0, "currency": "USD"},
        schema_type="invoice",
        schema_version="1.0.0",
        source=FieldSource(
            document_version_id="docv_1",
            parse_artifact_id="parse_1",
            page_number=1,
            block_id="p1-b1",
            char_start=0,
            char_end=10,
            quote="Total $99",
        ),
        model=ModelMetadata(extract_model="stub", prompt_hash="sha256:test"),
        confidence=Confidence(raw=0.9, calibrated=0.9),
        route_status="needs_review",
    )

    ledger = CorrectionLedger()
    e1 = ledger.record_edit(
        tenant_id="t1",
        extracted_field_id="f1",
        extracted_field=field,
        corrected_value={"amount": 100.0, "currency": "USD"},
        reviewer_id="reviewer_1",
        reason_code="typo",
    )
    assert e1.trust_score == 0.5

    ledger.promote(e1.id, promotion_status="trusted_patch")
    e2 = ledger.record_edit(
        tenant_id="t1",
        extracted_field_id="f2",
        extracted_field=field,
        corrected_value={"amount": 110.0, "currency": "USD"},
        reviewer_id="reviewer_1",
        reason_code="typo",
    )
    assert e2.trust_score > 0.5


def test_pii_redaction_in_run_status_response() -> None:
    from evidence_extraction_pipeline.security import redact_pii_in_value

    assert redact_pii_in_value("Call me at john@example.com") == "Call me at [REDACTED_EMAIL]"
    assert redact_pii_in_value({"vendor": "john@example.com"}) == {"vendor": "[REDACTED_EMAIL]"}
    assert redact_pii_in_value(42) == 42
