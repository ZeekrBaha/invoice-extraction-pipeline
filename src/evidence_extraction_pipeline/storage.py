"""Object storage abstraction for raw document bytes and parse artifacts.

Provides an S3-compatible interface used by ingestion and the parser worker.
In production, configure with OBJECT_STORAGE_PROVIDER=s3 and the standard
AWS_* environment variables (or Supabase Storage credentials).

The LocalObjectStorage backend writes to a directory on disk and is the
default for local development and tests.
"""
from __future__ import annotations

import os
from abc import ABC, abstractmethod
from pathlib import Path


class ObjectStorageClient(ABC):
    @abstractmethod
    def put(self, *, bucket: str, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        """Store data and return the full object path."""

    @abstractmethod
    def get(self, *, bucket: str, key: str) -> bytes:
        """Retrieve object bytes."""

    @abstractmethod
    def delete(self, *, bucket: str, key: str) -> None:
        """Delete an object (used by right-to-delete workflow)."""

    @abstractmethod
    def exists(self, *, bucket: str, key: str) -> bool:
        """Return True if the object exists."""

    def raw_document_key(self, *, tenant_id: str, file_sha256: str, filename: str) -> str:
        """Canonical key for a raw uploaded file, scoped by tenant."""
        ext = Path(filename).suffix or ".bin"
        return f"raw/{tenant_id}/{file_sha256}{ext}"

    def parse_artifact_key(self, *, tenant_id: str, document_version_id: str) -> str:
        return f"artifacts/{tenant_id}/{document_version_id}/parse.json"


class LocalObjectStorage(ObjectStorageClient):
    """Writes objects to the local filesystem under a base directory.

    Useful for development and integration tests without a real S3 bucket.
    """

    def __init__(self, base_dir: str | Path | None = None) -> None:
        self.base_dir = Path(base_dir or os.environ.get("OBJECT_STORAGE_LOCAL_DIR", "/tmp/eep-storage"))

    def _path(self, bucket: str, key: str) -> Path:
        p = self.base_dir / bucket / key
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def put(self, *, bucket: str, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        self._path(bucket, key).write_bytes(data)
        return f"{bucket}/{key}"

    def get(self, *, bucket: str, key: str) -> bytes:
        p = self._path(bucket, key)
        if not p.exists():
            raise FileNotFoundError(f"Object not found: {bucket}/{key}")
        return p.read_bytes()

    def delete(self, *, bucket: str, key: str) -> None:
        p = self._path(bucket, key)
        if p.exists():
            p.unlink()

    def exists(self, *, bucket: str, key: str) -> bool:
        return self._path(bucket, key).exists()


class S3ObjectStorage(ObjectStorageClient):
    """S3-compatible storage (AWS S3, Supabase Storage, MinIO, Cloudflare R2).

    Requires boto3 to be installed: pip install boto3
    Configure via environment variables:
        AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_DEFAULT_REGION
        OBJECT_STORAGE_ENDPOINT_URL  (for non-AWS S3-compatible services)
    """

    def __init__(self, endpoint_url: str | None = None) -> None:
        try:
            import boto3  # type: ignore
        except ImportError as exc:
            raise ImportError("boto3 is required for S3ObjectStorage: pip install boto3") from exc
        self._s3 = boto3.client(
            "s3",
            endpoint_url=endpoint_url or os.environ.get("OBJECT_STORAGE_ENDPOINT_URL"),
        )

    def put(self, *, bucket: str, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        self._s3.put_object(Bucket=bucket, Key=key, Body=data, ContentType=content_type)
        return f"{bucket}/{key}"

    def get(self, *, bucket: str, key: str) -> bytes:
        resp = self._s3.get_object(Bucket=bucket, Key=key)
        return resp["Body"].read()

    def delete(self, *, bucket: str, key: str) -> None:
        self._s3.delete_object(Bucket=bucket, Key=key)

    def exists(self, *, bucket: str, key: str) -> bool:
        try:
            self._s3.head_object(Bucket=bucket, Key=key)
            return True
        except Exception:
            return False


def get_storage_client() -> ObjectStorageClient:
    """Factory that reads OBJECT_STORAGE_PROVIDER from the environment."""
    provider = os.environ.get("OBJECT_STORAGE_PROVIDER", "local").strip().lower()
    if provider == "s3":
        return S3ObjectStorage()
    return LocalObjectStorage()
