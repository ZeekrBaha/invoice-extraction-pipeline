"""API key authentication and tenant isolation middleware.

All inbound requests must carry a valid API key in the X-API-Key header.
Each API key maps to exactly one tenant_id so the application layer never
needs to trust the caller-supplied tenant_id field.

For development, set API_KEY_<NAME>=<tenant_id> environment variables:
    API_KEY_alice=tenant-a
    API_KEY_bob=tenant-b

In production, replace ApiKeyStore with a database-backed lookup.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import APIKeyHeader


API_KEY_HEADER = "X-API-Key"
_api_key_scheme = APIKeyHeader(name=API_KEY_HEADER, auto_error=False)


@dataclass
class ApiKeyStore:
    """Maps API keys to tenant IDs.

    Loads keys prefixed with API_KEY_ from the environment on construction.
    In tests, pass key_to_tenant directly.
    """

    key_to_tenant: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_environment(cls) -> "ApiKeyStore":
        mapping: dict[str, str] = {}
        for env_key, env_val in os.environ.items():
            if env_key.startswith("API_KEY_") and env_val:
                api_key = env_key[len("API_KEY_"):]
                mapping[api_key] = env_val
        # Allow a single permissive dev key
        dev_key = os.environ.get("DEV_API_KEY")
        dev_tenant = os.environ.get("DEV_TENANT_ID", "dev-tenant")
        if dev_key:
            mapping[dev_key] = dev_tenant
        return cls(key_to_tenant=mapping)

    def authenticate(self, api_key: str) -> str | None:
        """Return tenant_id for the key, or None if invalid."""
        return self.key_to_tenant.get(api_key)


@dataclass(frozen=True)
class AuthenticatedTenant:
    tenant_id: str
    api_key: str


def make_tenant_dependency(store: ApiKeyStore):
    """Returns a FastAPI dependency that validates the API key and returns the tenant."""

    def get_current_tenant(
        api_key: Annotated[str | None, Depends(_api_key_scheme)],
    ) -> AuthenticatedTenant:
        if api_key is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing API key",
                headers={"WWW-Authenticate": "ApiKey"},
            )
        tenant_id = store.authenticate(api_key)
        if tenant_id is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Invalid API key",
            )
        return AuthenticatedTenant(tenant_id=tenant_id, api_key=api_key)

    return get_current_tenant


def assert_tenant_owns_resource(authenticated: AuthenticatedTenant, resource_tenant_id: str) -> None:
    """Raise 403 if the authenticated tenant doesn't match the resource's tenant."""
    if authenticated.tenant_id != resource_tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: resource belongs to a different tenant",
        )
