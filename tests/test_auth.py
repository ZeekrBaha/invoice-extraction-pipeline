"""Auth middleware and tenant isolation tests."""
import pytest
from fastapi.testclient import TestClient

from evidence_extraction_pipeline.auth import ApiKeyStore, assert_tenant_owns_resource, AuthenticatedTenant
from evidence_extraction_pipeline.app import create_app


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
