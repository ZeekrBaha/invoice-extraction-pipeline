"""Slice 49: Extended CorrectionEvent fields."""
from evidence_extraction_pipeline.corrections import CorrectionLedger
from evidence_extraction_pipeline.provenance import (
    Confidence,
    ExtractedField,
    FieldSource,
    ModelMetadata,
)


def _make_field() -> ExtractedField:
    return ExtractedField(
        field_path="invoice.total",
        value_raw="$21.65",
        value_normalized={"amount": 21.65, "currency": "USD"},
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


def test_correction_event_has_schema_version():
    ledger = CorrectionLedger()
    event = ledger.record_edit(
        tenant_id="tenant_a",
        extracted_field_id="run-1:0:invoice.total",
        extracted_field=_make_field(),
        corrected_value={"amount": 22.00, "currency": "USD"},
        reviewer_id="user_1",
        reason_code="typo",
        schema_version="1.0.0",
        model_version="gpt-4.1-mini",
        prompt_hash="sha256:abc",
        parser_version="0.1.0",
    )
    assert event.schema_version == "1.0.0"
    assert event.model_version == "gpt-4.1-mini"
    assert event.prompt_hash == "sha256:abc"
    assert event.parser_version == "0.1.0"


def test_correction_event_has_reviewer_role_and_prior_confidence():
    ledger = CorrectionLedger()
    event = ledger.record_edit(
        tenant_id="tenant_a",
        extracted_field_id="run-1:0:invoice.total",
        extracted_field=_make_field(),
        corrected_value={"amount": 22.00, "currency": "USD"},
        reviewer_id="user_1",
        reason_code="typo",
        reviewer_role="senior_reviewer",
        prior_confidence=0.9,
    )
    assert event.reviewer_role == "senior_reviewer"
    assert event.prior_confidence == 0.9


def test_correction_event_influence_score_computed():
    ledger = CorrectionLedger()
    event = ledger.record_edit(
        tenant_id="tenant_a",
        extracted_field_id="run-1:0:invoice.total",
        extracted_field=_make_field(),
        corrected_value={"amount": 22.00, "currency": "USD"},
        reviewer_id="user_1",
        reason_code="typo",
    )
    assert isinstance(event.influence_score, float)
    assert 0.0 <= event.influence_score <= 1.0
