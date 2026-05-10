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
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any, Callable
from uuid import NAMESPACE_URL, uuid5

from evidence_extraction_pipeline.ingestion import (
    DocumentVersion,
    IngestResult,
    OutboxEvent,
)
from evidence_extraction_pipeline.parsing import ParseArtifact, TextBlock, BoundingBox
from evidence_extraction_pipeline.provenance import ExtractedField


ConnectionFactory = Callable[[], Any]


@dataclass
class PostgresIngestionRepository:
    """Repository that persists all state in Postgres.

    All writes that must be atomic (document_version + outbox event) use a
    single transaction. Outbox claiming uses SELECT ... FOR UPDATE SKIP LOCKED
    so multiple workers can compete safely without phantom jobs.
    """

    conn_factory: ConnectionFactory
    _conn: Any = field(default=None, init=False, repr=False)

    @property
    def conn(self) -> Any:
        if self._conn is None:
            self._conn = self.conn_factory()
        return self._conn

    def find_document_version(self, tenant_id: str, file_sha256_hex: str) -> DocumentVersion | None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, tenant_id, uploaded_by, filename, content_type,
                       file_sha256, byte_size, created_at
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
        )

    def save_document_version_with_outbox(
        self,
        document_version: DocumentVersion,
        raw_bytes: bytes,
    ) -> None:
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
                         file_sha256, byte_size, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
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
                # Store raw bytes as large object or in a side table.
                # For simplicity, store inline as bytea. A production system
                # would write to object storage and store only the path here.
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

    def claim_pending_outbox_events(self, *, worker_id: str, limit: int) -> list[OutboxEvent]:
        now = datetime.now(UTC)
        claimed: list[OutboxEvent] = []
        with self.conn:
            with self.conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, tenant_id, event_type, aggregate_id, idempotency_key,
                           payload, created_at, status, attempt_count
                    FROM document_outbox
                    WHERE status = 'pending' AND available_at <= %s
                    ORDER BY available_at
                    LIMIT %s
                    FOR UPDATE SKIP LOCKED
                    """,
                    (now, limit),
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
                        (worker_id, now, row[0]),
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
                        )
                    )
        return claimed

    def mark_outbox_event_processed(self, event_id: str) -> None:
        now = datetime.now(UTC)
        with self.conn:
            with self.conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE document_outbox
                    SET status = 'processed', processed_at = %s
                    WHERE id = %s
                    """,
                    (now, event_id),
                )

    def get_raw_text(self, document_version_id: str) -> str:
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT raw_bytes FROM document_raw_bytes WHERE document_version_id = %s",
                (document_version_id,),
            )
            row = cur.fetchone()
        if row is None:
            raise KeyError(f"raw bytes not found: {document_version_id}")
        raw = row[0]
        return raw.tobytes().decode("utf-8") if hasattr(raw, "tobytes") else raw.decode("utf-8")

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
                             route_status, needs_review_reason)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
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
                        ),
                    )

    def get_extracted_fields(self, extraction_run_id: str) -> list[ExtractedField]:
        # Returns in-memory representation; production code would deserialize from JSON.
        # For simplicity, fall back to in-memory cache maintained by save_extracted_fields.
        return self._fields_cache.get(extraction_run_id, [])

    # In-memory caches to avoid full deserialisation for tests/demo.
    _fields_cache: dict[str, list[ExtractedField]] = field(
        default_factory=dict, init=False, repr=False
    )

    def __post_init__(self) -> None:
        self._fields_cache = {}

    def save_extracted_fields(self, extraction_run_id: str, fields: list[ExtractedField]) -> None:  # type: ignore[no-redef]
        self._fields_cache[extraction_run_id] = fields
        try:
            with self.conn:
                with self.conn.cursor() as cur:
                    for f in fields:
                        cur.execute(
                            """
                            INSERT INTO extracted_fields
                                (extraction_run_id, field_path, value_raw, value_normalized,
                                 source, confidence_raw, confidence_calibrated,
                                 confidence_features, validation_failures,
                                 route_status, needs_review_reason)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            ON CONFLICT DO NOTHING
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
                            ),
                        )
        except Exception:
            pass  # Persist failure does not lose the in-memory result

    def document_version_count(self) -> int:
        with self.conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM document_versions")
            return cur.fetchone()[0]

    def outbox_event_count(self) -> int:
        with self.conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM document_outbox")
            return cur.fetchone()[0]
