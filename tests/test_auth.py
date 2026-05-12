"""Auth middleware and tenant isolation tests."""
import pytest
from fastapi.testclient import TestClient

from evidence_extraction_pipeline.auth import ApiKeyStore, assert_tenant_owns_resource, AuthenticatedTenant
from evidence_extraction_pipeline.app import create_app
from evidence_extraction_pipeline.ingestion import InMemoryIngestionRepository
from evidence_extraction_pipeline.metrics import ExtractionCostRecord
from evidence_extraction_pipeline.pipeline import PipelineService


def test_api_key_store_authenticates_known_key():
    store = ApiKeyStore(key_to_tenant={"secret-key": "tenant-a"})
    assert store.authenticate("secret-key") == "tenant-a"


def test_api_key_store_returns_none_for_unknown_key():
    store = ApiKeyStore(key_to_tenant={"secret-key": "tenant-a"})
    assert store.authenticate("bad-key") is None


def test_assert_tenant_owns_resource_passes_for_matching_tenant():
    tenant = AuthenticatedTenant(tenant_id="tenant-a", api_key="k")
    assert_tenant_owns_resource(tenant, "tenant-a")  # should not raise


def test_assert_tenant_owns_resource_raises_for_wrong_tenant():
    from fastapi import HTTPException
    tenant = AuthenticatedTenant(tenant_id="tenant-a", api_key="k")
    with pytest.raises(HTTPException) as exc_info:
        assert_tenant_owns_resource(tenant, "tenant-b")
    assert exc_info.value.status_code == 403


def test_health_endpoint_requires_no_auth():
    """Health endpoint should be open (no auth required)."""
    app = create_app()
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200


def test_review_ui_endpoint_serves_html():
    app = create_app()
    client = TestClient(app)
    resp = client.get("/review")
    assert resp.status_code == 200
    assert "text/html" in resp.headers.get("content-type", "")


def test_review_edit_rejects_cross_tenant_mutation_when_auth_enabled():
    service = PipelineService()
    store = ApiKeyStore(key_to_tenant={"key-a": "tenant_a", "key-b": "tenant_b"})
    client = TestClient(create_app(pipeline_service=service, api_key_store=store))
    created = client.post(
        "/pipeline/text",
        headers={"X-API-Key": "key-a"},
        json={
            "tenant_id": "ignored_by_auth",
            "uploaded_by": "user_1",
            "filename": "invoice.txt",
            "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $99.00",
        },
    ).json()

    response = client.post(
        f"/review/{created['extraction_run_id']}/fields/invoice.total/edit",
        headers={"X-API-Key": "key-b"},
        json={
            "tenant_id": "tenant_a",
            "reviewer_id": "reviewer_1",
            "corrected_value": {"amount": 21.65, "currency": "USD"},
            "reason_code": "wrong_field",
        },
    )

    assert response.status_code == 403
    assert service.correction_ledger.events == []


def test_review_edit_uses_authenticated_tenant_instead_of_request_body():
    service = PipelineService()
    store = ApiKeyStore(key_to_tenant={"key-a": "tenant_a"})
    client = TestClient(create_app(pipeline_service=service, api_key_store=store))
    created = client.post(
        "/pipeline/text",
        headers={"X-API-Key": "key-a"},
        json={
            "tenant_id": "tenant_b",
            "uploaded_by": "user_1",
            "filename": "invoice.txt",
            "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $99.00",
        },
    ).json()

    response = client.post(
        f"/review/{created['extraction_run_id']}/fields/invoice.total/edit",
        headers={"X-API-Key": "key-a"},
        json={
            "tenant_id": "tenant_b",
            "reviewer_id": "reviewer_1",
            "corrected_value": {"amount": 21.65, "currency": "USD"},
            "reason_code": "wrong_field",
        },
    )

    assert response.status_code == 200
    assert service.correction_ledger.events[0].tenant_id == "tenant_a"


def test_correction_promotion_rejects_cross_tenant_mutation_when_auth_enabled():
    service = PipelineService()
    store = ApiKeyStore(key_to_tenant={"key-a": "tenant_a", "key-b": "tenant_b"})
    client = TestClient(create_app(pipeline_service=service, api_key_store=store))
    created = client.post(
        "/pipeline/text",
        headers={"X-API-Key": "key-a"},
        json={
            "tenant_id": "tenant_a",
            "uploaded_by": "user_1",
            "filename": "invoice.txt",
            "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $99.00",
        },
    ).json()
    correction = client.post(
        f"/review/{created['extraction_run_id']}/fields/invoice.total/edit",
        headers={"X-API-Key": "key-a"},
        json={
            "tenant_id": "tenant_a",
            "reviewer_id": "reviewer_1",
            "corrected_value": {"amount": 21.65, "currency": "USD"},
            "reason_code": "wrong_field",
        },
    ).json()

    response = client.post(
        f"/corrections/{correction['correction_event_id']}/promote",
        headers={"X-API-Key": "key-b"},
        json={"promotion_status": "trusted_patch"},
    )

    assert response.status_code == 403
    assert service.correction_ledger.events[0].promotion_status == "quarantined"


def test_delete_document_rejects_cross_tenant_mutation_when_auth_enabled():
    service = PipelineService()
    store = ApiKeyStore(key_to_tenant={"key-a": "tenant_a", "key-b": "tenant_b"})
    client = TestClient(create_app(pipeline_service=service, api_key_store=store))
    created = client.post(
        "/pipeline/text",
        headers={"X-API-Key": "key-a"},
        json={
            "tenant_id": "tenant_a",
            "uploaded_by": "user_1",
            "filename": "invoice.txt",
            "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
        },
    ).json()

    response = client.delete(
        f"/documents/{created['document_version_id']}",
        headers={"X-API-Key": "key-b"},
    )

    assert response.status_code == 403
    assert service.repository.get_document_version_by_id(created["document_version_id"]) is not None


def test_bulk_deactivate_sets_tenant_context_before_loading_corrections() -> None:
    class RecordingRepository(InMemoryIngestionRepository):
        def __init__(self) -> None:
            super().__init__()
            self.calls: list[tuple[str, str]] = []

        def set_tenant_context(self, tenant_id: str) -> None:
            self.calls.append(("set_tenant_context", tenant_id))

        def get_correction_event(self, event_id: str):
            self.calls.append(("get_correction_event", event_id))
            return super().get_correction_event(event_id)

    repository = RecordingRepository()
    service = PipelineService(repository=repository)
    store = ApiKeyStore(key_to_tenant={"key-a": "tenant_a"})
    client = TestClient(create_app(pipeline_service=service, api_key_store=store))
    created = client.post(
        "/pipeline/text",
        headers={"X-API-Key": "key-a"},
        json={
            "tenant_id": "ignored_by_auth",
            "uploaded_by": "user_1",
            "filename": "invoice.txt",
            "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $99.00",
        },
    ).json()
    correction = client.post(
        f"/review/{created['extraction_run_id']}/fields/invoice.total/edit",
        headers={"X-API-Key": "key-a"},
        json={
            "tenant_id": "ignored_by_auth",
            "reviewer_id": "reviewer_1",
            "corrected_value": {"amount": 21.65, "currency": "USD"},
            "reason_code": "wrong_field",
        },
    ).json()
    repository.calls.clear()

    response = client.post(
        "/corrections/bulk-deactivate",
        headers={"X-API-Key": "key-a"},
        json={"event_ids": [correction["correction_event_id"]]},
    )

    assert response.status_code == 200
    assert repository.calls[:2] == [
        ("set_tenant_context", "tenant_a"),
        ("get_correction_event", correction["correction_event_id"]),
    ]


def test_authenticated_metrics_are_filtered_to_api_key_tenant() -> None:
    service = PipelineService()
    store = ApiKeyStore(key_to_tenant={"key-a": "tenant_a", "key-b": "tenant_b"})
    client = TestClient(create_app(pipeline_service=service, api_key_store=store))
    tenant_a = client.post(
        "/pipeline/text",
        headers={"X-API-Key": "key-a"},
        json={
            "tenant_id": "ignored_by_auth",
            "uploaded_by": "user_1",
            "filename": "tenant-a.txt",
            "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
        },
    ).json()
    client.post(
        "/pipeline/text",
        headers={"X-API-Key": "key-b"},
        json={
            "tenant_id": "ignored_by_auth",
            "uploaded_by": "user_2",
            "filename": "tenant-b.txt",
            "text": "Invoice INV-2002\nSubtotal $40.00\nTax $3.30\nTotal Due $43.30",
        },
    )
    service.cost_ledger.record(
        ExtractionCostRecord(
            extraction_run_id="legacy-unattributed-run",
            model="openai-compatible-stub-invoice-extractor",
            tokens_input=1,
            tokens_output=1,
        )
    )

    operations = client.get(
        "/metrics/operations",
        headers={"X-API-Key": "key-a"},
    )
    costs = client.get(
        "/metrics/costs",
        headers={"X-API-Key": "key-a"},
    )

    assert operations.status_code == 200
    assert operations.json()["total_runs"] == 1
    assert costs.status_code == 200
    cost_body = costs.json()
    assert cost_body["record_count"] == 1
    assert [record["extraction_run_id"] for record in cost_body["records"]] == [
        tenant_a["extraction_run_id"]
    ]
