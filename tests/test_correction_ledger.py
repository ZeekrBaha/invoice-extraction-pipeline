import pytest

from evidence_extraction_pipeline.corrections import CorrectionLedger
from evidence_extraction_pipeline.provenance import (
    Confidence,
    ExtractedField,
    FieldSource,
    ModelMetadata,
)


def extracted_total_field() -> ExtractedField:
    return ExtractedField(
        field_path="invoice.total",
        value_raw="$99.00",
        value_normalized={"amount": 99.0, "currency": "USD"},
        schema_type="invoice",
        schema_version="1.0.0",
        source=FieldSource(
            document_version_id="docv_123",
            parse_artifact_id="parse_456",
            page_number=1,
            block_id="p1-b2",
            char_start=18,
            char_end=30,
            quote="Total Due $99.00",
        ),
        model=ModelMetadata(
            extract_model="gpt-4.1-mini",
            verify_model="gpt-4.1-mini",
            prompt_hash="sha256:abc123",
            few_shot_ids=[],
        ),
        confidence=Confidence(raw=0.91, calibrated=0.86, features={}),
        validation_failures=["subtotal + tax must equal total"],
        route_status="needs_review",
        needs_review_reason="validation failed",
    )


def test_reviewer_edit_creates_correction_event_without_overwriting_extracted_field() -> None:
    field = extracted_total_field()
    ledger = CorrectionLedger()

    event = ledger.record_edit(
        tenant_id="tenant_a",
        extracted_field_id="field_123",
        extracted_field=field,
        corrected_value={"amount": 21.65, "currency": "USD"},
        reviewer_id="reviewer_1",
        reason_code="wrong_field",
    )

    assert event.tenant_id == "tenant_a"
    assert event.extracted_field_id == "field_123"
    assert event.field_path == "invoice.total"
    assert event.original_value == {"amount": 99.0, "currency": "USD"}
    assert event.corrected_value == {"amount": 21.65, "currency": "USD"}
    assert event.reviewer_id == "reviewer_1"
    assert event.reason_code == "wrong_field"
    assert event.promotion_status == "quarantined"
    assert event.trust_score == 1.0
    assert ledger.events == [event]
    assert field.value_normalized == {"amount": 99.0, "currency": "USD"}


def test_correction_event_requires_a_changed_value() -> None:
    field = extracted_total_field()
    ledger = CorrectionLedger()

    with pytest.raises(ValueError, match="must differ"):
        ledger.record_edit(
            tenant_id="tenant_a",
            extracted_field_id="field_123",
            extracted_field=field,
            corrected_value={"amount": 99.0, "currency": "USD"},
            reviewer_id="reviewer_1",
            reason_code="wrong_field",
        )


def test_promote_correction_to_trusted_patch_records_status_transition() -> None:
    ledger = CorrectionLedger()
    event = ledger.record_edit(
        tenant_id="tenant_a",
        extracted_field_id="field_123",
        extracted_field=extracted_total_field(),
        corrected_value={"amount": 21.65, "currency": "USD"},
        reviewer_id="reviewer_1",
        reason_code="wrong_field",
    )

    promoted = ledger.promote(event.id, promotion_status="trusted_patch")

    assert promoted.id == event.id
    assert promoted.promotion_status == "trusted_patch"
    assert ledger.events[0].promotion_status == "trusted_patch"
