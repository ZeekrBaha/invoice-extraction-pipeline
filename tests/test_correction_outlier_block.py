"""Slice 50: Outlier check blocking promotion to trusted_patch."""
import pytest
from evidence_extraction_pipeline.corrections import CorrectionLedger, OutlierDetected
from evidence_extraction_pipeline.provenance import (
    Confidence,
    ExtractedField,
    FieldSource,
    ModelMetadata,
)


def _make_field(value: dict | None = None) -> ExtractedField:
    return ExtractedField(
        field_path="invoice.total",
        value_raw="$21.65",
        value_normalized=value or {"amount": 21.65, "currency": "USD"},
        schema_type="invoice",
        schema_version="1.0.0",
        source=FieldSource(
            document_version_id="docv_1",
            parse_artifact_id="parse_1",
            page_number=1,
            block_id="p1-b1",
            char_start=0,
            char_end=5,
            quote="Total",
        ),
        model=ModelMetadata(extract_model="gpt-4.1-mini", prompt_hash="sha256:abc"),
        confidence=Confidence(raw=0.9, calibrated=0.9, features={}),
        validation_failures=[],
        route_status="auto_accepted",
        needs_review_reason=None,
    )


def test_outlier_blocks_promotion_when_value_type_mismatch():
    ledger = CorrectionLedger()
    event = ledger.record_edit(
        tenant_id="tenant_a",
        extracted_field_id="run-1:0:invoice.total",
        extracted_field=_make_field(),
        corrected_value="not a dict",  # wrong type
        reviewer_id="user_1",
        reason_code="typo",
    )
    with pytest.raises(OutlierDetected):
        ledger.promote(event.id, promotion_status="trusted_patch", run_outlier_check=True)


def test_promote_to_trusted_patch_passes_when_valid():
    ledger = CorrectionLedger()
    event = ledger.record_edit(
        tenant_id="tenant_a",
        extracted_field_id="run-1:0:invoice.total",
        extracted_field=_make_field(),
        corrected_value={"amount": 22.00, "currency": "USD"},
        reviewer_id="user_1",
        reason_code="typo",
    )
    promoted = ledger.promote(event.id, promotion_status="trusted_patch", run_outlier_check=True)
    assert promoted.promotion_status == "trusted_patch"


def test_outlier_check_skipped_by_default():
    ledger = CorrectionLedger()
    event = ledger.record_edit(
        tenant_id="tenant_a",
        extracted_field_id="run-1:0:invoice.total",
        extracted_field=_make_field(),
        corrected_value="not a dict",
        reviewer_id="user_1",
        reason_code="typo",
    )
    # No error when run_outlier_check=False (default)
    promoted = ledger.promote(event.id, promotion_status="trusted_patch")
    assert promoted.promotion_status == "trusted_patch"
