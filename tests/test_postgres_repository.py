import json
from datetime import UTC, datetime
import pytest

from evidence_extraction_pipeline.corrections import CorrectionEvent
from evidence_extraction_pipeline.db.postgres_repository import PostgresIngestionRepository
from evidence_extraction_pipeline.ingestion import DocumentVersion, ExtractionRunRecord, OutboxEvent
from evidence_extraction_pipeline.provenance import (
    Confidence,
    ExtractedField,
    FieldSource,
    ModelMetadata,
)
from evidence_extraction_pipeline.review_queue import ReviewQueueItem


class FakeStorage:
    def __init__(self):
        self.objects = {}
        self.put_calls = []
        self.delete_calls = []

    def raw_document_key(self, *, tenant_id: str, file_sha256: str, filename: str) -> str:
        return f"raw/{tenant_id}/{file_sha256}.txt"

    def put(self, *, bucket: str, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        self.put_calls.append((bucket, key, data, content_type))
        self.objects[(bucket, key)] = data
        return f"{bucket}/{key}"

    def get(self, *, bucket: str, key: str) -> bytes:
        return self.objects[(bucket, key)]

    def delete(self, *, bucket: str, key: str) -> None:
        self.delete_calls.append((bucket, key))
        self.objects.pop((bucket, key), None)

    def exists(self, *, bucket: str, key: str) -> bool:
        return (bucket, key) in self.objects


def _field() -> ExtractedField:
    return ExtractedField(
        field_path="invoice.total",
        value_raw="$21.65",
        value_normalized={"amount": 21.65, "currency": "USD"},
        schema_type="invoice",
        schema_version="1.0.0",
        source=FieldSource(
            document_version_id="00000000-0000-0000-0000-000000000001",
            parse_artifact_id="00000000-0000-0000-0000-000000000002",
            page_number=1,
            block_id="p1-b1",
            char_start=0,
            char_end=18,
            quote="Total Due $21.65",
        ),
        model=ModelMetadata(
            extract_model="gpt-4.1-mini",
            verify_model=None,
            prompt_hash="sha256:test",
            provider="openai",
        ),
        confidence=Confidence(
            raw=0.91,
            calibrated=0.86,
            features={"citation_present": True},
        ),
        validation_failures=[],
        route_status="auto_accepted",
        needs_review_reason=None,
    )


class ExplodingCursor:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, *args, **kwargs):
        raise RuntimeError("database unavailable")


class ExplodingConnection:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def cursor(self):
        return ExplodingCursor()


def test_postgres_save_extracted_fields_propagates_database_errors():
    repo = PostgresIngestionRepository(lambda: ExplodingConnection())

    with pytest.raises(RuntimeError, match="database unavailable"):
        repo.save_extracted_fields("00000000-0000-0000-0000-000000000003", [_field()])


class FetchCursor:
    def __init__(self, rows):
        self.rows = rows
        self.executed = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, query, params=None):
        self.executed.append((query, params))

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class FetchConnection:
    def __init__(self, rows):
        self.cursor_obj = FetchCursor(rows)

    def cursor(self):
        return self.cursor_obj


def test_postgres_get_extracted_fields_deserializes_persisted_rows():
    source = {
        "document_version_id": "00000000-0000-0000-0000-000000000001",
        "parse_artifact_id": "00000000-0000-0000-0000-000000000002",
        "page_number": 1,
        "block_id": "p1-b1",
        "char_start": 0,
        "char_end": 18,
        "quote": "Total Due $21.65",
        "bbox": None,
    }
    rows = [
        (
            "invoice.total",
            json.dumps("$21.65"),
            json.dumps({"amount": 21.65, "currency": "USD"}),
            json.dumps(source),
            0.91,
            0.86,
            json.dumps({"citation_present": True}),
            json.dumps([]),
            "auto_accepted",
            None,
            "invoice",
            "1.0.0",
            "gpt-4.1-mini",
            None,
            "sha256:test",
        )
    ]
    conn = FetchConnection(rows)
    repo = PostgresIngestionRepository(lambda: conn)

    fields = repo.get_extracted_fields("00000000-0000-0000-0000-000000000003")

    assert len(fields) == 1
    field = fields[0]
    assert field.field_path == "invoice.total"
    assert field.value_normalized == {"amount": 21.65, "currency": "USD"}
    assert field.source and field.source.quote == "Total Due $21.65"
    assert field.model.extract_model == "gpt-4.1-mini"
    assert field.confidence.calibrated == 0.86


def test_postgres_save_document_version_uses_object_storage_when_configured():
    storage = FakeStorage()
    conn = RecordingConnection()
    repo = PostgresIngestionRepository(
        lambda: conn,
        storage_client=storage,
        raw_bucket="raw-documents",
    )
    created_at = __import__("datetime").datetime.now(__import__("datetime").UTC)

    repo.save_document_version_with_outbox(
        DocumentVersion(
            id="00000000-0000-0000-0000-000000000001",
            tenant_id="tenant_a",
            uploaded_by="user_1",
            filename="invoice.txt",
            content_type="text/plain",
            file_sha256="abc123",
            byte_size=11,
            created_at=created_at,
        ),
        b"hello world",
    )

    assert storage.put_calls == [
        ("raw-documents", "raw/tenant_a/abc123.txt", b"hello world", "text/plain")
    ]
    statements = [query for query, _ in conn.cursor_obj.executed]
    assert not any("document_raw_bytes" in query for query in statements)
    document_version_insert = next(
        params
        for query, params in conn.cursor_obj.executed
        if "INSERT INTO document_versions" in query
    )
    assert document_version_insert[7] == "raw-documents/raw/tenant_a/abc123.txt"


def test_postgres_set_tenant_context_sets_rls_guc():
    conn = RecordingConnection()
    repo = PostgresIngestionRepository(lambda: conn)

    repo.set_tenant_context("tenant_a")

    assert conn.cursor_obj.executed == [
        ("SELECT set_config('app.tenant_id', %s, false)", ("tenant_a",))
    ]


def test_postgres_set_worker_context_sets_transaction_local_guc():
    conn = RecordingConnection()
    repo = PostgresIngestionRepository(lambda: conn)

    repo.set_worker_context()

    assert conn.cursor_obj.executed == [
        ("SELECT set_config('app.worker_mode', 'true', true)", None)
    ]


def test_postgres_outbox_completion_methods_set_worker_context():
    conn = RecordingConnection()
    repo = PostgresIngestionRepository(lambda: conn)

    repo.mark_outbox_event_processed("00000000-0000-0000-0000-000000000009")
    repo.mark_outbox_event_failed("00000000-0000-0000-0000-000000000010", "parse error")

    statements = [query for query, _ in conn.cursor_obj.executed]
    assert statements.count("SELECT set_config('app.worker_mode', 'true', true)") == 2
    assert any("SET status = 'processed'" in query for query in statements)
    assert any("SET status = 'failed'" in query for query in statements)
    assert sum("locked_by = NULL" in query for query in statements) == 2
    assert sum("locked_until = NULL" in query for query in statements) == 2


def test_postgres_claim_outbox_sets_future_lock_expiration():
    event_id = "00000000-0000-0000-0000-000000000011"
    created_at = datetime.now(UTC)
    conn = SequencedConnection([
        [
            (
                event_id,
                "tenant_a",
                "parse_document",
                "00000000-0000-0000-0000-000000000001",
                "parse_document:docv_1",
                {"document_version_id": "00000000-0000-0000-0000-000000000001"},
                created_at,
                "pending",
                0,
            )
        ]
    ])
    repo = PostgresIngestionRepository(lambda: conn)

    claimed = repo.claim_pending_outbox_events(worker_id="worker_1", limit=1)

    select_params = next(
        params
        for query, params in conn.cursor_obj.executed
        if "FOR UPDATE SKIP LOCKED" in query
    )
    select_query = next(
        query
        for query, _ in conn.cursor_obj.executed
        if "FOR UPDATE SKIP LOCKED" in query
    )
    update_params = next(
        params
        for query, params in conn.cursor_obj.executed
        if "locked_until = %s" in query
    )
    assert claimed == [
        OutboxEvent(
            id=event_id,
            tenant_id="tenant_a",
            event_type="parse_document",
            aggregate_id="00000000-0000-0000-0000-000000000001",
            idempotency_key="parse_document:docv_1",
            payload={"document_version_id": "00000000-0000-0000-0000-000000000001"},
            created_at=created_at,
            status="processing",
            attempt_count=1,
            locked_by="worker_1",
            locked_until=update_params[1],
        )
    ]
    assert update_params[1] > select_params[0]
    assert select_params[0] == select_params[1]
    assert "locked_until IS NULL" in select_query


class RecordingCursor:
    def __init__(self):
        self.executed = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, query, params=None):
        self.executed.append((query, params))

    def fetchone(self):
        return None


class RecordingConnection:
    def __init__(self):
        self.cursor_obj = RecordingCursor()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def cursor(self):
        return self.cursor_obj


class SequencedCursor:
    def __init__(self, fetch_results):
        self.fetch_results = list(fetch_results)
        self.executed = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, query, params=None):
        self.executed.append((query, params))

    def fetchone(self):
        result = self.fetch_results.pop(0)
        return result

    def fetchall(self):
        result = self.fetch_results.pop(0)
        return result


class SequencedConnection:
    def __init__(self, fetch_results):
        self.cursor_obj = SequencedCursor(fetch_results)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def cursor(self):
        return self.cursor_obj


def test_postgres_save_extraction_run_persists_run_metadata():
    conn = RecordingConnection()
    repo = PostgresIngestionRepository(lambda: conn)

    repo.save_extraction_run(
        ExtractionRunRecord(
            id="00000000-0000-0000-0000-000000000003",
            tenant_id="tenant_a",
            document_version_id="00000000-0000-0000-0000-000000000001",
            schema_type="invoice",
            schema_version="1.0.0",
            prompt_hash="sha256:test",
            extract_model="gpt-4.1-mini",
            verify_model=None,
            status="completed",
            latency_ms=123,
            cost_usd=0.01,
        )
    )

    assert conn.cursor_obj.executed
    query, params = next(
        (query, params)
        for query, params in conn.cursor_obj.executed
        if "INSERT INTO extraction_runs" in query
    )
    assert "INSERT INTO extraction_runs" in query
    assert params == (
        "00000000-0000-0000-0000-000000000003",
        "tenant_a",
        "00000000-0000-0000-0000-000000000001",
        "invoice",
        "1.0.0",
        "sha256:test",
        "gpt-4.1-mini",
        None,
        "completed",
        "{}",
        0.01,
        123,
    )


def test_postgres_update_extraction_run_metrics_persists_tokens_cost_and_latency():
    conn = RecordingConnection()
    repo = PostgresIngestionRepository(lambda: conn)

    repo.update_extraction_run_metrics(
        "00000000-0000-0000-0000-000000000003",
        tokens={"input": 10, "output": 24, "cached_input": 0, "retry_count": 0},
        cost_usd=0.02,
        latency_ms=456,
    )

    assert conn.cursor_obj.executed
    query, params = conn.cursor_obj.executed[0]
    assert "UPDATE extraction_runs" in query
    assert params == (
        '{"input": 10, "output": 24, "cached_input": 0, "retry_count": 0}',
        0.02,
        456,
        "00000000-0000-0000-0000-000000000003",
    )


def test_postgres_save_review_queue_item_persists_item():
    conn = RecordingConnection()
    repo = PostgresIngestionRepository(lambda: conn)
    item = ReviewQueueItem(
        id="00000000-0000-0000-0000-000000000004",
        tenant_id="tenant_a",
        extraction_run_id="00000000-0000-0000-0000-000000000003",
        status="pending",
        field_paths=["invoice.total"],
        priority=10,
        needs_review_reasons={"invoice.total": "validation failed"},
        created_at=__import__("datetime").datetime.now(__import__("datetime").UTC),
    )

    repo.save_review_queue_item(item)

    assert conn.cursor_obj.executed
    query, params = next(
        (query, params)
        for query, params in conn.cursor_obj.executed
        if "INSERT INTO review_queue" in query
    )
    assert "INSERT INTO review_queue" in query
    assert params == (
        "00000000-0000-0000-0000-000000000004",
        "tenant_a",
        "00000000-0000-0000-0000-000000000003",
        ["invoice.total"],
        "pending",
        10,
        None,
        None,
    )


def test_postgres_list_review_queue_items_deserializes_rows():
    created_at = __import__("datetime").datetime.now(__import__("datetime").UTC)
    rows = [
        (
            "00000000-0000-0000-0000-000000000004",
            "tenant_a",
            "00000000-0000-0000-0000-000000000003",
            ["invoice.total"],
            "pending",
            10,
            None,
            None,
            created_at,
        )
    ]
    repo = PostgresIngestionRepository(lambda: FetchConnection(rows))

    items = repo.list_review_queue_items(tenant_id="tenant_a")

    assert len(items) == 1
    assert items[0].id == "00000000-0000-0000-0000-000000000004"
    assert items[0].tenant_id == "tenant_a"
    assert items[0].extraction_run_id == "00000000-0000-0000-0000-000000000003"
    assert items[0].field_paths == ["invoice.total"]
    assert items[0].priority == 10
    assert items[0].created_at == created_at


def test_postgres_claim_review_queue_item_updates_lock():
    conn = RecordingConnection()
    repo = PostgresIngestionRepository(lambda: conn)

    item = repo.claim_review_queue_item(
        item_id="00000000-0000-0000-0000-000000000004",
        reviewer_id="reviewer_1",
        lock_duration_seconds=300,
    )

    assert item is None
    assert conn.cursor_obj.executed
    query, params = conn.cursor_obj.executed[0]
    assert "UPDATE review_queue" in query
    assert "locked_by = %s" in query
    assert params[0] == "reviewer_1"
    assert params[2] == "00000000-0000-0000-0000-000000000004"
    assert params[3] == "reviewer_1"


def test_postgres_release_review_queue_item_clears_lock():
    conn = RecordingConnection()
    repo = PostgresIngestionRepository(lambda: conn)

    item = repo.release_review_queue_item(
        item_id="00000000-0000-0000-0000-000000000004",
        reviewer_id="reviewer_1",
    )

    assert item is None
    assert conn.cursor_obj.executed
    query, params = conn.cursor_obj.executed[0]
    assert "UPDATE review_queue" in query
    assert "locked_by = NULL" in query
    assert params == (
        "00000000-0000-0000-0000-000000000004",
        "reviewer_1",
    )


def test_postgres_save_correction_event_persists_event():
    conn = RecordingConnection()
    repo = PostgresIngestionRepository(lambda: conn)
    created_at = __import__("datetime").datetime.now(__import__("datetime").UTC)
    event = CorrectionEvent(
        id="00000000-0000-0000-0000-000000000005",
        tenant_id="tenant_a",
        extracted_field_id="run_1:0:invoice.total",
        field_path="invoice.total",
        original_value={"amount": 99.0, "currency": "USD"},
        corrected_value={"amount": 21.65, "currency": "USD"},
        source={"quote": "Total Due $99.00"},
        reviewer_id="reviewer_1",
        reason_code="wrong_field",
        promotion_status="quarantined",
        trust_score=0.5,
        influence_score=0.3,
        created_at=created_at,
        schema_version="1.0.0",
        model_version="gpt-4.1-mini",
        prompt_hash="sha256:test",
        parser_version="0.1.0",
        reviewer_role="qa",
        prior_confidence=0.86,
    )

    repo.save_correction_event(event)

    assert conn.cursor_obj.executed
    query, params = next(
        (query, params)
        for query, params in conn.cursor_obj.executed
        if "INSERT INTO correction_events" in query
    )
    assert "INSERT INTO correction_events" in query
    assert params[0] == "00000000-0000-0000-0000-000000000005"
    assert params[1] == "tenant_a"
    assert params[4] == '{"amount": 99.0, "currency": "USD"}'
    assert params[5] == '{"amount": 21.65, "currency": "USD"}'
    assert params[9] == "quarantined"
    assert params[13:] == (
        "1.0.0",
        "gpt-4.1-mini",
        "sha256:test",
        "0.1.0",
        "qa",
        0.86,
    )


def test_postgres_update_correction_promotion_status_persists_status():
    conn = RecordingConnection()
    repo = PostgresIngestionRepository(lambda: conn)

    updated = repo.update_correction_promotion_status(
        "00000000-0000-0000-0000-000000000005",
        promotion_status="trusted_patch",
    )

    assert updated is None
    assert conn.cursor_obj.executed
    query, params = conn.cursor_obj.executed[0]
    assert "UPDATE correction_events" in query
    assert params == (
        "trusted_patch",
        "trusted_patch",
        "00000000-0000-0000-0000-000000000005",
    )


def test_postgres_bulk_update_correction_promotion_status_updates_each_event():
    conn = RecordingConnection()
    repo = PostgresIngestionRepository(lambda: conn)

    updated = repo.bulk_update_correction_promotion_status(
        [
            "00000000-0000-0000-0000-000000000005",
            "00000000-0000-0000-0000-000000000006",
        ],
        promotion_status="retracted",
    )

    assert updated == []
    assert len(conn.cursor_obj.executed) == 2
    assert conn.cursor_obj.executed[0][1] == (
        "retracted",
        "retracted",
        "00000000-0000-0000-0000-000000000005",
    )
    assert conn.cursor_obj.executed[1][1] == (
        "retracted",
        "retracted",
        "00000000-0000-0000-0000-000000000006",
    )


def test_postgres_list_trusted_correction_events_filters_by_field_and_status():
    repo = PostgresIngestionRepository(lambda: FetchConnection([]))

    events = repo.list_trusted_correction_events(field_path="invoice.total")

    assert events == []
    query, params = repo.conn.cursor_obj.executed[0]
    assert "FROM correction_events" in query
    assert "promotion_status = 'trusted_patch'" in query
    assert params == ("invoice.total",)


def test_postgres_delete_document_cascades_derivative_rows():
    created_at = __import__("datetime").datetime.now(__import__("datetime").UTC)
    document_row = (
        "00000000-0000-0000-0000-000000000001",
        "tenant_a",
        "user_1",
        "invoice.txt",
        "text/plain",
        "abc123",
        100,
        created_at,
        "documents/raw/tenant_a/abc123.txt",
    )
    conn = SequencedConnection([
        document_row,
        [("00000000-0000-0000-0000-000000000003",)],
    ])
    repo = PostgresIngestionRepository(lambda: conn)

    deleted = repo.delete_document("00000000-0000-0000-0000-000000000001")

    assert deleted is True
    statements = [query for query, _ in conn.cursor_obj.executed]
    assert any("DELETE FROM correction_events" in query for query in statements)
    assert any("DELETE FROM review_queue" in query for query in statements)
    assert any("DELETE FROM extracted_fields" in query for query in statements)
    assert any("DELETE FROM extraction_runs" in query for query in statements)
    assert any("DELETE FROM parse_artifacts" in query for query in statements)
    assert any("DELETE FROM document_versions" in query for query in statements)
