from pydantic import ValidationError
import pytest

from evidence_extraction_pipeline.provenance import (
    Confidence,
    ExtractedField,
    FieldSource,
    ModelMetadata,
)


def test_extracted_field_carries_full_provenance_contract() -> None:
    field = ExtractedField(
        field_path="invoice.total",
        value_raw="$21.65",
        value_normalized={"amount": 21.65, "currency": "USD"},
        schema_type="invoice",
        schema_version="1.0.0",
        source=FieldSource(
            document_version_id="docv_123",
            parse_artifact_id="parse_456",
            page_number=1,
            block_id="p1-b2",
            char_start=18,
            char_end=30,
            quote="Total Due $21.65",
        ),
        model=ModelMetadata(
            extract_model="gpt-4.1-mini",
            verify_model="gpt-4.1-mini",
            prompt_hash="sha256:abc123",
            few_shot_ids=["correction_1"],
        ),
        confidence=Confidence(
            raw=0.91,
            calibrated=0.86,
            features={
                "citation_present": True,
                "validator_passed": True,
                "ocr_confidence": 0.94,
                "judge_agreement": 0.88,
            },
        ),
        validation_failures=[],
        route_status="auto_accepted",
        needs_review_reason=None,
    )

    assert field.field_path == "invoice.total"
    assert field.source.block_id == "p1-b2"
    assert field.confidence.calibrated == 0.86
    assert field.is_review_required is False
    assert field.provenance_key == "docv_123:parse_456:p1-b2:18:30"


def test_extracted_field_requires_source_evidence_for_auto_acceptance() -> None:
    with pytest.raises(ValidationError, match="source evidence"):
        ExtractedField(
            field_path="invoice.total",
            value_raw="$21.65",
            value_normalized={"amount": 21.65, "currency": "USD"},
            schema_type="invoice",
            schema_version="1.0.0",
            source=None,
            model=ModelMetadata(
                extract_model="gpt-4.1-mini",
                verify_model="gpt-4.1-mini",
                prompt_hash="sha256:abc123",
                few_shot_ids=[],
            ),
            confidence=Confidence(raw=0.91, calibrated=0.86, features={}),
            validation_failures=[],
            route_status="auto_accepted",
            needs_review_reason=None,
        )


def test_low_confidence_or_validation_failures_require_review() -> None:
    field = ExtractedField(
        field_path="invoice.total",
        value_raw="$21.65",
        value_normalized={"amount": 21.65, "currency": "USD"},
        schema_type="invoice",
        schema_version="1.0.0",
        source=FieldSource(
            document_version_id="docv_123",
            parse_artifact_id="parse_456",
            page_number=1,
            block_id="p1-b2",
            char_start=18,
            char_end=30,
            quote="Total Due $21.65",
        ),
        model=ModelMetadata(
            extract_model="gpt-4.1-mini",
            verify_model="gpt-4.1-mini",
            prompt_hash="sha256:abc123",
            few_shot_ids=[],
        ),
        confidence=Confidence(raw=0.52, calibrated=0.48, features={}),
        validation_failures=["subtotal + tax must equal total"],
        route_status="needs_review",
        needs_review_reason="low confidence; validation failed",
    )

    assert field.is_review_required is True
