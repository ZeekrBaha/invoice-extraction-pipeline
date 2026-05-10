"""Object storage client tests."""
import tempfile
from pathlib import Path

from evidence_extraction_pipeline.storage import LocalObjectStorage


def test_put_and_get_roundtrip():
    with tempfile.TemporaryDirectory() as tmpdir:
        storage = LocalObjectStorage(base_dir=tmpdir)
        storage.put(bucket="raw", key="tenant-a/abc.pdf", data=b"hello pdf")
        result = storage.get(bucket="raw", key="tenant-a/abc.pdf")
        assert result == b"hello pdf"


def test_exists_returns_true_after_put():
    with tempfile.TemporaryDirectory() as tmpdir:
        storage = LocalObjectStorage(base_dir=tmpdir)
        assert not storage.exists(bucket="raw", key="missing.pdf")
        storage.put(bucket="raw", key="missing.pdf", data=b"data")
        assert storage.exists(bucket="raw", key="missing.pdf")


def test_delete_removes_object():
    with tempfile.TemporaryDirectory() as tmpdir:
        storage = LocalObjectStorage(base_dir=tmpdir)
        storage.put(bucket="raw", key="to-delete.pdf", data=b"bye")
        storage.delete(bucket="raw", key="to-delete.pdf")
        assert not storage.exists(bucket="raw", key="to-delete.pdf")


def test_raw_document_key_includes_tenant_and_hash():
    storage = LocalObjectStorage()
    key = storage.raw_document_key(tenant_id="tenant-a", file_sha256="abc123", filename="invoice.pdf")
    assert "tenant-a" in key
    assert "abc123" in key
    assert key.endswith(".pdf")
