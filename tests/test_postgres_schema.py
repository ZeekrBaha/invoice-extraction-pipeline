from pathlib import Path


SCHEMA_SQL = Path("src/evidence_extraction_pipeline/db/schema.sql")


def test_schema_defines_tenant_rls_policies_for_protected_tables() -> None:
    sql = SCHEMA_SQL.read_text()

    for table in [
        "documents",
        "document_versions",
        "parse_artifacts",
        "document_outbox",
        "extraction_runs",
        "extracted_fields",
        "review_queue",
        "correction_events",
    ]:
        assert f"ALTER TABLE {table}" in sql
        assert f"ENABLE ROW LEVEL SECURITY" in sql
        assert f"{table}_tenant_isolation" in sql

    assert "current_setting('app.tenant_id', true)" in sql
    assert "document_outbox_worker_claim" in sql
    assert "current_setting('app.worker_mode', true) = 'true'" in sql


def test_schema_child_rls_policies_follow_parent_tenant() -> None:
    sql = SCHEMA_SQL.read_text()

    assert "FROM document_versions dv" in sql
    assert "dv.id = parse_artifacts.document_version_id" in sql
    assert "FROM extraction_runs er" in sql
    assert "er.id = extracted_fields.extraction_run_id" in sql
