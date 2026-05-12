"""Postgres-backed ingestion repository.

Implements the same interface as InMemoryIngestionRepository using raw SQL
so it can be swapped in without changing the rest of the application.

Requires a database connection factory that returns a DB-API 2.0 compatible
connection (e.g., psycopg3, asyncpg in sync mode, or any compatible driver).

Usage::

    import psycopg
    conn_factory = lambda: psycopg.connect(os.environ["DATABASE_URL"])
    repo = PostgresIngestionRepository(conn_factory)

The schema must be applied first via db/schema.sql.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Any, Callable
from uuid import NAMESPACE_URL, uuid5

from evidence_extraction_pipeline.ingestion import (
    DocumentVersion,
    ExtractionRunRecord,
    IngestResult,
    OutboxEvent,
)
from evidence_extraction_pipeline.corrections import CorrectionEvent
from evidence_extraction_pipeline.parsing import ParseArtifact, TextBlock, BoundingBox
from evidence_extraction_pipeline.provenance import (
    Confidence,
    ExtractedField,
    FieldSource,
    ModelMetadata,
)
from evidence_extraction_pipeline.review_queue import ReviewQueueItem
from evidence_extraction_pipeline.storage import ObjectStorageClient


ConnectionFactory = Callable[[], Any]
OUTBOX_LOCK_DURATION_SECONDS = 300


@dataclass
class PostgresIngestionRepository:
    """Repository that persists all state in Postgres.

    All writes that must be atomic (document_version + outbox event) use a
    single transaction. Outbox claiming uses SELECT ... FOR UPDATE SKIP LOCKED
    so multiple workers can compete safely without phantom jobs.
    """

    conn_factory: ConnectionFactory
    storage_client: ObjectStorageClient | None = None
    raw_bucket: str = "documents"
    _conn: Any = field(default=None, init=False, repr=False)

    @property
    def conn(self) -> Any:
        if self._conn is None:
            self._conn = self.conn_factory()
        return self._conn

    def set_tenant_context(self, tenant_id: str) -> None:
        """Set the tenant GUC consumed by row-level security policies."""
        with self.conn.cursor() as cur:
            cur.execute("SELECT set_config('app.tenant_id', %s, false)", (tenant_id,))

    def set_worker_context(self) -> None:
        """Set the worker GUC consumed by cross-tenant outbox RLS policies."""
        with self.conn.cursor() as cur:
            cur.execute("SELECT set_config('app.worker_mode', 'true', true)")

    def find_document_version(self, tenant_id: str, file_sha256_hex: str) -> DocumentVersion | None:
        self.set_tenant_context(tenant_id)
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, tenant_id, uploaded_by, filename, content_type,
                       file_sha256, byte_size, created_at, file_path
                FROM document_versions
                WHERE tenant_id = %s AND file_sha256 = %s
                LIMIT 1
                """,
                (tenant_id, file_sha256_hex),
            )
            row = cur.fetchone()
        if row is None:
            return None
        return DocumentVersion(
            id=str(row[0]),
            tenant_id=row[1],
            uploaded_by=row[2],
            filename=row[3],
            content_type=row[4],
            file_sha256=row[5],
            byte_size=row[6],
            created_at=row[7],
            file_path=row[8],
        )

    def get_document_version_by_id(self, document_version_id: str) -> DocumentVersion | None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, tenant_id, uploaded_by, filename, content_type,
                       file_sha256, byte_size, created_at, file_path
                FROM document_versions
                WHERE id = %s
                LIMIT 1
                """,
                (document_version_id,),
            )
            row = cur.fetchone()
        if row is None:
            return None
        return DocumentVersion(
            id=str(row[0]),
            tenant_id=row[1],
            uploaded_by=row[2],
            filename=row[3],
            content_type=row[4],
            file_sha256=row[5],
            byte_size=row[6],
            created_at=row[7],
            file_path=row[8],
        )

    def get_run_ids_for_document(self, document_version_id: str) -> list[str]:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT id
                FROM extraction_runs
                WHERE document_version_id = %s
                """,
                (document_version_id,),
            )
            rows = cur.fetchall()
        return [str(row[0]) for row in rows]

    def save_document_version_with_outbox(
        self,
        document_version: DocumentVersion,
        raw_bytes: bytes,
    ) -> None:
        self.set_tenant_context(document_version.tenant_id)
        file_path = document_version.file_path
        if self.storage_client is not None:
            key = self.storage_client.raw_document_key(
                tenant_id=document_version.tenant_id,
                file_sha256=document_version.file_sha256,
                filename=document_version.filename,
            )
            file_path = self.storage_client.put(
                bucket=self.raw_bucket,
                key=key,
                data=raw_bytes,
                content_type=document_version.content_type,
            )
        idempotency_key = f"parse_document:{document_version.id}"
        outbox_id = str(uuid5(NAMESPACE_URL, idempotency_key))
        with self.conn:
            with self.conn.cursor() as cur:
                # Upsert document row
                cur.execute(
                    """
                    INSERT INTO documents (id, tenant_id, uploaded_by, source_type, status, created_at)
                    VALUES (%s, %s, %s, 'file', 'pending', %s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (document_version.id, document_version.tenant_id,
                     document_version.uploaded_by, document_version.created_at),
                )
                # Insert document_version
                cur.execute(
                    """
                    INSERT INTO document_versions
                        (id, document_id, tenant_id, uploaded_by, filename, content_type,
                         file_sha256, file_path, byte_size, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (tenant_id, file_sha256) DO NOTHING
                    """,
                    (
                        document_version.id,
                        document_version.id,  # document_id == version_id for simplicity
                        document_version.tenant_id,
                        document_version.uploaded_by,
                        document_version.filename,
                        document_version.content_type,
                        document_version.file_sha256,
                        file_path,
                        document_version.byte_size,
                        document_version.created_at,
                    ),
                )
                # Insert outbox event in the same transaction
                cur.execute(
                    """
                    INSERT INTO document_outbox
                        (id, tenant_id, event_type, aggregate_id, payload, idempotency_key)
                    VALUES (%s, %s, 'parse_document', %s, %s, %s)
                    ON CONFLICT (idempotency_key) DO NOTHING
                    """,
                    (
                        outbox_id,
                        document_version.tenant_id,
                        document_version.id,
                        json.dumps({"document_version_id": document_version.id}),
                        idempotency_key,
                    ),
                )
                if self.storage_client is None:
                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS document_raw_bytes (
                            document_version_id UUID PRIMARY KEY,
                            raw_bytes BYTEA NOT NULL
                        )
                        """,
                    )
                    cur.execute(
                        """
                        INSERT INTO document_raw_bytes (document_version_id, raw_bytes)
                        VALUES (%s, %s)
                        ON CONFLICT (document_version_id) DO NOTHING
                        """,
                        (document_version.id, raw_bytes),
                    )

    def delete_document(self, document_version_id: str) -> bool:
        document_version = self.get_document_version_by_id(document_version_id)
        if document_version is None:
            return False

        run_ids = self.get_run_ids_for_document(document_version_id)
        if self.storage_client is not None and document_version.file_path:
            bucket, key = _split_object_path(document_version.file_path)
            self.storage_client.delete(bucket=bucket, key=key)
        with self.conn:
            with self.conn.cursor() as cur:
                for run_id in run_ids:
                    cur.execute(
                        "DELETE FROM correction_events WHERE extracted_field_id LIKE %s",
                        (f"{run_id}:%",),
                    )
                cur.execute(
                    "DELETE FROM review_queue WHERE extraction_run_id = ANY(%s)",
                    (run_ids,),
                )
                cur.execute(
                    "DELETE FROM extracted_fields WHERE extraction_run_id = ANY(%s)",
                    (run_ids,),
                )
                cur.execute(
                    "DELETE FROM extraction_runs WHERE document_version_id = %s",
                    (document_version_id,),
                )
                cur.execute(
                    "DELETE FROM parse_artifacts WHERE document_version_id = %s",
                    (document_version_id,),
                )
                cur.execute(
                    "DELETE FROM document_outbox WHERE payload->>'document_version_id' = %s",
                    (document_version_id,),
                )
                cur.execute(
                    "DELETE FROM document_raw_bytes WHERE document_version_id = %s",
                    (document_version_id,),
                )
                cur.execute(
                    "DELETE FROM document_versions WHERE id = %s",
                    (document_version_id,),
                )
                cur.execute(
                    "DELETE FROM documents WHERE id = %s",
                    (document_version_id,),
                )
        return True

    def claim_pending_outbox_events(self, *, worker_id: str, limit: int) -> list[OutboxEvent]:
        self.set_worker_context()
        now = datetime.now(UTC)
        locked_until = now + timedelta(seconds=OUTBOX_LOCK_DURATION_SECONDS)
        claimed: list[OutboxEvent] = []
        with self.conn:
            with self.conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, tenant_id, event_type, aggregate_id, idempotency_key,
                           payload, created_at, status, attempt_count
                    FROM document_outbox
                    WHERE (
                        status = 'pending'
                        OR (
                            status = 'processing'
                            AND (
                                locked_until IS NULL
                                OR locked_until < %s
                            )
                        )
                    )
                      AND available_at <= %s
                    ORDER BY available_at
                    LIMIT %s
                    FOR UPDATE SKIP LOCKED
                    """,
                    (now, now, limit),
                )
                rows = cur.fetchall()
                for row in rows:
                    event_id = str(row[0])
                    cur.execute(
                        """
                        UPDATE document_outbox
                        SET status = 'processing',
                            attempt_count = attempt_count + 1,
                            locked_by = %s,
                            locked_until = %s
                        WHERE id = %s
                        """,
                        (worker_id, locked_until, row[0]),
                    )
                    claimed.append(
                        OutboxEvent(
                            id=event_id,
                            tenant_id=row[1],
                            event_type=row[2],
                            aggregate_id=str(row[3]),
                            idempotency_key=row[4],
                            payload=row[5] if isinstance(row[5], dict) else json.loads(row[5]),
                            created_at=row[6],
                            status="processing",
                            attempt_count=row[8] + 1,
                            locked_by=worker_id,
                            locked_until=locked_until,
                        )
                    )
        return claimed

    def mark_outbox_event_processed(self, event_id: str) -> None:
        self.set_worker_context()
        now = datetime.now(UTC)
        with self.conn:
            with self.conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE document_outbox
                    SET status = 'processed',
                        processed_at = %s,
                        locked_by = NULL,
                        locked_until = NULL
                    WHERE id = %s
                    """,
                    (now, event_id),
                )

    def mark_outbox_event_failed(self, event_id: str, error: str) -> None:
        self.set_worker_context()
        now = datetime.now(UTC)
        with self.conn:
            with self.conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE document_outbox
                    SET status = 'failed',
                        processed_at = %s,
                        locked_by = NULL,
                        locked_until = NULL,
                        last_error = %s
                    WHERE id = %s
                    """,
                    (now, error, event_id),
                )

    def get_raw_text(self, document_version_id: str) -> str:
        raw_bytes = self.get_raw_bytes(document_version_id)
        return raw_bytes.decode("utf-8")

    def get_raw_bytes(self, document_version_id: str) -> bytes:
        document_version = self.get_document_version_by_id(document_version_id)
        if (
            document_version is not None
            and document_version.file_path
            and self.storage_client is not None
        ):
            bucket, key = _split_object_path(document_version.file_path)
            return self.storage_client.get(bucket=bucket, key=key)

        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT raw_bytes FROM document_raw_bytes WHERE document_version_id = %s",
                (document_version_id,),
            )
            row = cur.fetchone()
        if row is None:
            raise KeyError(f"raw bytes not found: {document_version_id}")
        raw = row[0]
        return raw.tobytes() if hasattr(raw, "tobytes") else bytes(raw)

    def save_parse_artifact(self, artifact: ParseArtifact) -> None:
        blocks_json = json.dumps([
            {
                "block_id": b.block_id,
                "page_number": b.page_number,
                "text": b.text,
                "char_start": b.char_start,
                "char_end": b.char_end,
                "bbox": {"x0": b.bbox.x0, "y0": b.bbox.y0, "x1": b.bbox.x1, "y1": b.bbox.y1}
                        if b.bbox else None,
                "ocr_confidence": b.ocr_confidence,
                "reading_order": b.reading_order,
            }
            for b in artifact.blocks
        ])
        with self.conn:
            with self.conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO parse_artifacts
                        (document_version_id, parser_name, parser_version,
                         page_count, ocr_used, quality, blocks, tables)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT DO NOTHING
                    """,
                    (
                        artifact.document_version_id,
                        artifact.parser_name,
                        artifact.parser_version,
                        artifact.page_count,
                        artifact.ocr_used,
                        json.dumps(artifact.quality),
                        blocks_json,
                        json.dumps([]),
                    ),
                )

    def get_parse_artifact(self, document_version_id: str) -> ParseArtifact | None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT document_version_id, parser_name, parser_version,
                       page_count, ocr_used, blocks, quality
                FROM parse_artifacts
                WHERE document_version_id = %s
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (document_version_id,),
            )
            row = cur.fetchone()
        if row is None:
            return None
        raw_blocks = row[5] if isinstance(row[5], list) else json.loads(row[5])
        blocks = [
            TextBlock(
                block_id=b["block_id"],
                page_number=b["page_number"],
                text=b["text"],
                char_start=b["char_start"],
                char_end=b["char_end"],
                bbox=BoundingBox(**b["bbox"]) if b.get("bbox") else None,
                ocr_confidence=b.get("ocr_confidence"),
                reading_order=b.get("reading_order"),
            )
            for b in raw_blocks
        ]
        quality = row[6] if isinstance(row[6], dict) else json.loads(row[6])
        return ParseArtifact(
            document_version_id=str(row[0]),
            parser_name=row[1],
            parser_version=row[2],
            page_count=row[3],
            ocr_used=row[4],
            blocks=blocks,
            quality=quality,
        )

    def save_extraction_run(self, run: ExtractionRunRecord) -> None:
        self.set_tenant_context(run.tenant_id)
        with self.conn:
            with self.conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO extraction_runs
                        (id, tenant_id, document_version_id, schema_type,
                         schema_version, prompt_hash, extract_model,
                         verify_model, status, tokens, cost_usd, latency_ms)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                        status = EXCLUDED.status,
                        tokens = EXCLUDED.tokens,
                        cost_usd = EXCLUDED.cost_usd,
                        latency_ms = EXCLUDED.latency_ms
                    """,
                    (
                        run.id,
                        run.tenant_id,
                        run.document_version_id,
                        run.schema_type,
                        run.schema_version,
                        run.prompt_hash,
                        run.extract_model,
                        run.verify_model,
                        run.status,
                        json.dumps(run.tokens),
                        run.cost_usd,
                        run.latency_ms,
                    ),
                )

    def update_extraction_run_metrics(
        self,
        extraction_run_id: str,
        *,
        tokens: dict,
        cost_usd: float,
        latency_ms: int,
    ) -> None:
        with self.conn:
            with self.conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE extraction_runs
                    SET tokens = %s,
                        cost_usd = %s,
                        latency_ms = %s
                    WHERE id = %s
                    """,
                    (
                        json.dumps(tokens),
                        cost_usd,
                        latency_ms,
                        extraction_run_id,
                    ),
                )

    def get_extraction_run(self, extraction_run_id: str) -> ExtractionRunRecord | None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, tenant_id, document_version_id, schema_type,
                       schema_version, prompt_hash, extract_model,
                       verify_model, status, tokens, latency_ms, cost_usd
                FROM extraction_runs
                WHERE id = %s
                LIMIT 1
                """,
                (extraction_run_id,),
            )
            row = cur.fetchone()
        if row is None:
            return None
        return ExtractionRunRecord(
            id=str(row[0]),
            tenant_id=row[1],
            document_version_id=str(row[2]),
            schema_type=row[3],
            schema_version=row[4],
            prompt_hash=row[5],
            extract_model=row[6],
            verify_model=row[7],
            status=row[8],
            tokens=_json_value(row[9]) or {},
            latency_ms=row[10],
            cost_usd=float(row[11]) if row[11] is not None else None,
        )

    def get_extracted_fields(self, extraction_run_id: str) -> list[ExtractedField]:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    f.field_path,
                    f.value_raw,
                    f.value_normalized,
                    f.source,
                    f.confidence_raw,
                    f.confidence_calibrated,
                    f.confidence_features,
                    f.validation_failures,
                    f.route_status,
                    f.needs_review_reason,
                    COALESCE(r.schema_type, 'invoice') AS schema_type,
                    COALESCE(r.schema_version, '1.0.0') AS schema_version,
                    COALESCE(r.extract_model, 'unknown') AS extract_model,
                    r.verify_model,
                    COALESCE(r.prompt_hash, 'sha256:unknown') AS prompt_hash,
                    COALESCE(f.correction_event_ids, '[]'::jsonb) AS correction_event_ids
                FROM extracted_fields f
                LEFT JOIN extraction_runs r ON r.id = f.extraction_run_id
                WHERE f.extraction_run_id = %s
                ORDER BY f.created_at, f.field_path
                """,
                (extraction_run_id,),
            )
            rows = cur.fetchall()

        return [_field_from_row(row) for row in rows]

    def save_extracted_fields(self, extraction_run_id: str, fields: list[ExtractedField]) -> None:
        with self.conn:
            with self.conn.cursor() as cur:
                for f in fields:
                    cur.execute(
                        """
                        INSERT INTO extracted_fields
                            (extraction_run_id, field_path, value_raw, value_normalized,
                             source, confidence_raw, confidence_calibrated,
                             confidence_features, validation_failures,
                             route_status, needs_review_reason, correction_event_ids)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            extraction_run_id,
                            f.field_path,
                            json.dumps(f.value_raw),
                            json.dumps(f.value_normalized),
                            json.dumps(f.source.model_dump()) if f.source else None,
                            f.confidence.raw,
                            f.confidence.calibrated,
                            json.dumps(f.confidence.features),
                            json.dumps(f.validation_failures),
                            f.route_status,
                            f.needs_review_reason,
                            json.dumps(f.correction_event_ids),
                        ),
                    )

    def add_correction_event_id_to_field(
        self,
        *,
        extraction_run_id: str,
        field_path: str,
        correction_event_id: str,
    ) -> None:
        with self.conn:
            with self.conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE extracted_fields
                    SET correction_event_ids = (
                        SELECT jsonb_agg(DISTINCT value)
                        FROM jsonb_array_elements_text(
                            correction_event_ids || to_jsonb(%s::text)
                        ) AS value
                    )
                    WHERE extraction_run_id = %s
                      AND field_path = %s
                    """,
                    (correction_event_id, extraction_run_id, field_path),
                )

    def save_review_queue_item(self, item: ReviewQueueItem) -> None:
        self.set_tenant_context(item.tenant_id)
        with self.conn:
            with self.conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO review_queue
                        (id, tenant_id, extraction_run_id, field_paths, status,
                         priority, locked_by, locked_until)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                        status = EXCLUDED.status,
                        priority = EXCLUDED.priority,
                        locked_by = EXCLUDED.locked_by,
                        locked_until = EXCLUDED.locked_until
                    """,
                    (
                        item.id,
                        item.tenant_id,
                        item.extraction_run_id,
                        item.field_paths,
                        item.status,
                        item.priority,
                        item.locked_by,
                        item.locked_until,
                    ),
                )

    def list_review_queue_items(self, *, tenant_id: str | None = None) -> list[ReviewQueueItem]:
        with self.conn.cursor() as cur:
            if tenant_id is None:
                cur.execute(
                    """
                    SELECT id, tenant_id, extraction_run_id, field_paths, status,
                           priority, locked_by, locked_until, created_at
                    FROM review_queue
                    WHERE status IN ('pending', 'locked')
                    ORDER BY priority DESC, created_at
                    """
                )
            else:
                cur.execute(
                    """
                    SELECT id, tenant_id, extraction_run_id, field_paths, status,
                           priority, locked_by, locked_until, created_at
                    FROM review_queue
                    WHERE tenant_id = %s AND status IN ('pending', 'locked')
                    ORDER BY priority DESC, created_at
                    """,
                    (tenant_id,),
                )
            rows = cur.fetchall()
        return [_review_queue_item_from_row(row) for row in rows]

    def claim_review_queue_item(
        self,
        *,
        item_id: str,
        reviewer_id: str,
        lock_duration_seconds: int,
    ) -> ReviewQueueItem | None:
        now = datetime.now(UTC)
        locked_until = now + timedelta(seconds=lock_duration_seconds)
        with self.conn:
            with self.conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE review_queue
                    SET status = 'locked',
                        locked_by = %s,
                        locked_until = %s
                    WHERE id = %s
                      AND (
                        status = 'pending'
                        OR (
                            status = 'locked'
                            AND (
                                locked_by = %s
                                OR locked_until IS NULL
                                OR locked_until < %s
                            )
                        )
                      )
                    RETURNING id, tenant_id, extraction_run_id, field_paths, status,
                              priority, locked_by, locked_until, created_at
                    """,
                    (reviewer_id, locked_until, item_id, reviewer_id, now),
                )
                row = cur.fetchone()
        return _review_queue_item_from_row(row) if row else None

    def release_review_queue_item(
        self,
        *,
        item_id: str,
        reviewer_id: str,
    ) -> ReviewQueueItem | None:
        with self.conn:
            with self.conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE review_queue
                    SET status = 'pending',
                        locked_by = NULL,
                        locked_until = NULL
                    WHERE id = %s
                      AND locked_by = %s
                    RETURNING id, tenant_id, extraction_run_id, field_paths, status,
                              priority, locked_by, locked_until, created_at
                    """,
                    (item_id, reviewer_id),
                )
                row = cur.fetchone()
        return _review_queue_item_from_row(row) if row else None

    def save_correction_event(self, event: CorrectionEvent) -> None:
        self.set_tenant_context(event.tenant_id)
        with self.conn:
            with self.conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO correction_events
                        (id, tenant_id, extracted_field_id, field_path,
                         original_value, corrected_value, source, reviewer_id,
                         reason_code, promotion_status, trust_score,
                         influence_score, created_at, schema_version,
                         model_version, prompt_hash, parser_version,
                         reviewer_role, prior_confidence)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                        promotion_status = EXCLUDED.promotion_status,
                        influence_score = EXCLUDED.influence_score
                    """,
                    (
                        event.id,
                        event.tenant_id,
                        event.extracted_field_id,
                        event.field_path,
                        json.dumps(event.original_value),
                        json.dumps(event.corrected_value),
                        json.dumps(event.source) if event.source else None,
                        event.reviewer_id,
                        event.reason_code,
                        event.promotion_status,
                        event.trust_score,
                        event.influence_score,
                        event.created_at,
                        event.schema_version,
                        event.model_version,
                        event.prompt_hash,
                        event.parser_version,
                        event.reviewer_role,
                        event.prior_confidence,
                    ),
                )

    def get_correction_event(self, event_id: str) -> CorrectionEvent | None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, tenant_id, extracted_field_id, field_path,
                       original_value, corrected_value, source, reviewer_id,
                       reason_code, promotion_status, trust_score,
                       influence_score, created_at, schema_version,
                       model_version, prompt_hash, parser_version,
                       reviewer_role, prior_confidence
                FROM correction_events
                WHERE id = %s
                LIMIT 1
                """,
                (event_id,),
            )
            row = cur.fetchone()
        return _correction_event_from_row(row) if row else None

    def update_correction_promotion_status(
        self,
        event_id: str,
        *,
        promotion_status: str,
    ) -> CorrectionEvent | None:
        with self.conn:
            with self.conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE correction_events
                    SET promotion_status = %s,
                        retracted_at = CASE WHEN %s = 'retracted' THEN NOW() ELSE retracted_at END
                    WHERE id = %s
                    RETURNING id, tenant_id, extracted_field_id, field_path,
                              original_value, corrected_value, source, reviewer_id,
                              reason_code, promotion_status, trust_score,
                              influence_score, created_at, schema_version,
                              model_version, prompt_hash, parser_version,
                              reviewer_role, prior_confidence
                    """,
                    (promotion_status, promotion_status, event_id),
                )
                row = cur.fetchone()
        return _correction_event_from_row(row) if row else None

    def bulk_update_correction_promotion_status(
        self,
        event_ids: list[str],
        *,
        promotion_status: str,
    ) -> list[CorrectionEvent]:
        updated: list[CorrectionEvent] = []
        for event_id in event_ids:
            event = self.update_correction_promotion_status(
                event_id,
                promotion_status=promotion_status,
            )
            if event is not None:
                updated.append(event)
        return updated

    def list_trusted_correction_events(self, *, field_path: str) -> list[CorrectionEvent]:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, tenant_id, extracted_field_id, field_path,
                       original_value, corrected_value, source, reviewer_id,
                       reason_code, promotion_status, trust_score,
                       influence_score, created_at, schema_version,
                       model_version, prompt_hash, parser_version,
                       reviewer_role, prior_confidence
                FROM correction_events
                WHERE field_path = %s
                  AND promotion_status = 'trusted_patch'
                ORDER BY trust_score DESC, created_at DESC
                """,
                (field_path,),
            )
            rows = cur.fetchall()
        return [_correction_event_from_row(row) for row in rows]

    def document_version_count(self) -> int:
        with self.conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM document_versions")
            return cur.fetchone()[0]

    def outbox_event_count(self) -> int:
        with self.conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM document_outbox")
            return cur.fetchone()[0]


def _json_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (dict, list, int, float, bool)):
        return value
    if isinstance(value, bytes):
        value = value.decode("utf-8")
    if isinstance(value, str):
        return json.loads(value)
    return value


def _split_object_path(path: str) -> tuple[str, str]:
    bucket, sep, key = path.partition("/")
    if not sep or not bucket or not key:
        raise ValueError(f"invalid object path: {path}")
    return bucket, key


def _field_from_row(row: Any) -> ExtractedField:
    source_data = _json_value(row[3])
    return ExtractedField(
        field_path=row[0],
        value_raw=_json_value(row[1]),
        value_normalized=_json_value(row[2]),
        schema_type=row[10],
        schema_version=row[11],
        source=FieldSource(**source_data) if source_data else None,
        model=ModelMetadata(
            extract_model=row[12],
            verify_model=row[13],
            prompt_hash=row[14],
        ),
        confidence=Confidence(
            raw=float(row[4]),
            calibrated=float(row[5]),
            features=_json_value(row[6]) or {},
        ),
        validation_failures=_json_value(row[7]) or [],
        route_status=row[8],
        needs_review_reason=row[9],
        correction_event_ids=_json_value(row[15]) if len(row) > 15 else [],
    )


def _review_queue_item_from_row(row: Any) -> ReviewQueueItem:
    return ReviewQueueItem(
        id=str(row[0]),
        tenant_id=row[1],
        extraction_run_id=str(row[2]),
        field_paths=list(row[3]),
        status=row[4],
        priority=row[5],
        locked_by=row[6],
        locked_until=row[7],
        created_at=row[8],
        needs_review_reasons={},
    )


def _correction_event_from_row(row: Any) -> CorrectionEvent:
    return CorrectionEvent(
        id=str(row[0]),
        tenant_id=row[1],
        extracted_field_id=row[2],
        field_path=row[3],
        original_value=_json_value(row[4]),
        corrected_value=_json_value(row[5]),
        source=_json_value(row[6]),
        reviewer_id=row[7],
        reason_code=row[8],
        promotion_status=row[9],
        trust_score=float(row[10]),
        influence_score=float(row[11]) if row[11] is not None else None,
        created_at=row[12],
        schema_version=row[13],
        model_version=row[14],
        prompt_hash=row[15],
        parser_version=row[16],
        reviewer_role=row[17],
        prior_confidence=float(row[18]) if row[18] is not None else None,
    )
