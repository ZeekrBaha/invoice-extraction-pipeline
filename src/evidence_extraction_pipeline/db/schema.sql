-- Evidence Extraction Pipeline — Postgres schema
-- Run with: psql $DATABASE_URL -f schema.sql

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- ─── Documents ───────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS documents (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       TEXT NOT NULL,
    uploaded_by     TEXT NOT NULL,
    source_type     TEXT NOT NULL DEFAULT 'file',
    status          TEXT NOT NULL DEFAULT 'pending',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at      TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS documents_tenant_idx ON documents(tenant_id);

CREATE TABLE IF NOT EXISTS document_versions (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id         UUID NOT NULL REFERENCES documents(id),
    tenant_id           TEXT NOT NULL,
    uploaded_by         TEXT NOT NULL,
    filename            TEXT NOT NULL,
    content_type        TEXT NOT NULL,
    file_sha256         TEXT NOT NULL,
    file_path           TEXT,
    byte_size           INTEGER NOT NULL,
    canonical_source_id TEXT,
    source_etag         TEXT,
    parser_version      TEXT,
    metadata            JSONB NOT NULL DEFAULT '{}',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, file_sha256)
);

CREATE INDEX IF NOT EXISTS doc_versions_tenant_sha_idx ON document_versions(tenant_id, file_sha256);

-- ─── Parse Artifacts ─────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS parse_artifacts (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_version_id UUID NOT NULL REFERENCES document_versions(id),
    parser_name         TEXT NOT NULL,
    parser_version      TEXT NOT NULL,
    artifact_version    TEXT NOT NULL DEFAULT '1',
    page_count          INTEGER NOT NULL DEFAULT 1,
    ocr_used            BOOLEAN NOT NULL DEFAULT FALSE,
    quality             JSONB NOT NULL DEFAULT '{}',
    blocks              JSONB NOT NULL DEFAULT '[]',
    tables              JSONB NOT NULL DEFAULT '[]',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS parse_artifacts_doc_version_idx ON parse_artifacts(document_version_id);

-- ─── Outbox (durable async work queue) ───────────────────────────────────────

CREATE TABLE IF NOT EXISTS document_outbox (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id         TEXT NOT NULL,
    event_type        TEXT NOT NULL,
    aggregate_id      TEXT NOT NULL,
    payload           JSONB NOT NULL DEFAULT '{}',
    idempotency_key   TEXT NOT NULL UNIQUE,
    status            TEXT NOT NULL DEFAULT 'pending',
    available_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    attempt_count     INTEGER NOT NULL DEFAULT 0,
    locked_by         TEXT,
    locked_until      TIMESTAMPTZ,
    processed_at      TIMESTAMPTZ,
    last_error        TEXT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS outbox_status_available_idx ON document_outbox(status, available_at)
    WHERE status = 'pending';

-- ─── Extraction ──────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS extraction_runs (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           TEXT NOT NULL,
    document_version_id UUID NOT NULL REFERENCES document_versions(id),
    parse_artifact_id   UUID REFERENCES parse_artifacts(id),
    schema_type         TEXT NOT NULL,
    schema_version      TEXT NOT NULL,
    prompt_hash         TEXT,
    extract_model       TEXT,
    verify_model        TEXT,
    few_shot_snapshot_id TEXT,
    status              TEXT NOT NULL DEFAULT 'pending',
    tokens              JSONB NOT NULL DEFAULT '{}',
    cost_usd            NUMERIC(12,6),
    latency_ms          INTEGER,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS extraction_runs_tenant_idx ON extraction_runs(tenant_id);

CREATE TABLE IF NOT EXISTS extracted_fields (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    extraction_run_id       UUID NOT NULL REFERENCES extraction_runs(id),
    field_path              TEXT NOT NULL,
    value_raw               JSONB,
    value_normalized        JSONB,
    source                  JSONB,
    confidence_raw          NUMERIC(5,4),
    confidence_calibrated   NUMERIC(5,4),
    confidence_features     JSONB NOT NULL DEFAULT '{}',
    validation_failures     JSONB NOT NULL DEFAULT '[]',
    route_status            TEXT NOT NULL,
    needs_review_reason     TEXT,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS extracted_fields_run_idx ON extracted_fields(extraction_run_id);

-- ─── Review ──────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS review_queue (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           TEXT NOT NULL,
    extraction_run_id   UUID NOT NULL REFERENCES extraction_runs(id),
    field_paths         TEXT[] NOT NULL,
    status              TEXT NOT NULL DEFAULT 'pending',
    priority            INTEGER NOT NULL DEFAULT 5,
    locked_by           TEXT,
    locked_until        TIMESTAMPTZ,
    reviewed_by         TEXT,
    reviewed_at         TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS review_queue_tenant_status_idx ON review_queue(tenant_id, status);

-- ─── Corrections ─────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS correction_events (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           TEXT NOT NULL,
    extracted_field_id  TEXT NOT NULL,
    field_path          TEXT NOT NULL,
    original_value      JSONB,
    corrected_value     JSONB,
    source              JSONB,
    reviewer_id         TEXT NOT NULL,
    reason_code         TEXT NOT NULL,
    promotion_status    TEXT NOT NULL DEFAULT 'quarantined',
    trust_score         NUMERIC(5,4) NOT NULL DEFAULT 1.0,
    influence_score     NUMERIC(5,4),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    retracted_at        TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS correction_events_field_path_idx ON correction_events(field_path, promotion_status);
CREATE INDEX IF NOT EXISTS correction_events_tenant_idx ON correction_events(tenant_id);

-- ─── Evaluation ──────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS eval_sets (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            TEXT NOT NULL,
    version         TEXT NOT NULL,
    schema_type     TEXT NOT NULL,
    split           TEXT NOT NULL DEFAULT 'test',
    source          TEXT,
    synthetic_flag  BOOLEAN NOT NULL DEFAULT FALSE,
    layout_cluster  TEXT,
    doc_count       INTEGER NOT NULL DEFAULT 0,
    frozen_at       TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (name, version)
);

CREATE TABLE IF NOT EXISTS gold_extractions (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    eval_set_id         UUID NOT NULL REFERENCES eval_sets(id),
    document_version_id UUID REFERENCES document_versions(id),
    field_path          TEXT NOT NULL,
    value_raw           TEXT,
    value_normalized    JSONB,
    source              JSONB,
    annotator_id        TEXT,
    adjudication_status TEXT NOT NULL DEFAULT 'pending',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS gold_extractions_eval_set_idx ON gold_extractions(eval_set_id);

CREATE TABLE IF NOT EXISTS eval_runs (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    eval_set_id     UUID NOT NULL REFERENCES eval_sets(id),
    commit_sha      TEXT,
    parser_version  TEXT,
    prompt_hash     TEXT,
    schema_version  TEXT,
    model_versions  JSONB NOT NULL DEFAULT '{}',
    temperature     NUMERIC(3,2),
    run_kind        TEXT NOT NULL DEFAULT 'manual',
    started_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at    TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS eval_results (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    eval_run_id     UUID NOT NULL REFERENCES eval_runs(id),
    field_path      TEXT NOT NULL,
    exact_match     BOOLEAN,
    normalized_match BOOLEAN,
    tp              INTEGER NOT NULL DEFAULT 0,
    fp              INTEGER NOT NULL DEFAULT 0,
    fn              INTEGER NOT NULL DEFAULT 0,
    confidence      NUMERIC(5,4),
    error_class     TEXT,
    latency_ms      INTEGER,
    cost_usd        NUMERIC(12,6)
);

CREATE INDEX IF NOT EXISTS eval_results_run_idx ON eval_results(eval_run_id);

-- ─── Row-Level Security (tenant isolation) ───────────────────────────────────

ALTER TABLE documents            ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_versions    ENABLE ROW LEVEL SECURITY;
ALTER TABLE parse_artifacts      ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_outbox      ENABLE ROW LEVEL SECURITY;
ALTER TABLE extraction_runs      ENABLE ROW LEVEL SECURITY;
ALTER TABLE extracted_fields     ENABLE ROW LEVEL SECURITY;
ALTER TABLE review_queue         ENABLE ROW LEVEL SECURITY;
ALTER TABLE correction_events    ENABLE ROW LEVEL SECURITY;

-- Workers and the API service connect as the app role and set app.tenant_id per request.
-- Example policy (enable for each table that has tenant_id):
-- CREATE POLICY tenant_isolation ON documents
--     USING (tenant_id = current_setting('app.tenant_id', true));
