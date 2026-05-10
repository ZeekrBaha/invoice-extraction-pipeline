from evidence_extraction_pipeline.provenance import Confidence, FieldSource, ModelMetadata
from evidence_extraction_pipeline.routing import (
    InvoiceValidationResult,
    route_invoice_total,
    validate_invoice_totals,
)


def field_source() -> FieldSource:
    return FieldSource(
        document_version_id="docv_123",
        parse_artifact_id="parse_456",
        page_number=1,
        block_id="p1-b2",
        char_start=18,
        char_end=30,
        quote="Total Due $21.65",
    )


def model_metadata() -> ModelMetadata:
    return ModelMetadata(
        extract_model="gpt-4.1-mini",
        verify_model="gpt-4.1-mini",
        prompt_hash="sha256:abc123",
        few_shot_ids=[],
    )


def test_validate_invoice_totals_flags_mismatch() -> None:
    result = validate_invoice_totals(subtotal=20.0, tax=1.65, total=99.0)

    assert result == InvoiceValidationResult(
        passed=False,
        failures=["subtotal + tax must equal total"],
    )


def test_route_invoice_total_sends_validation_failure_to_review() -> None:
    field = route_invoice_total(
        raw_value="$99.00",
        amount=99.0,
        currency="USD",
        subtotal=20.0,
        tax=1.65,
        source=field_source(),
        model=model_metadata(),
        confidence=Confidence(raw=0.91, calibrated=0.86, features={}),
    )

    assert field.route_status == "needs_review"
    assert field.validation_failures == ["subtotal + tax must equal total"]
    assert field.needs_review_reason == "validation failed"
    assert field.is_review_required is True


def test_route_invoice_total_sends_low_confidence_to_review() -> None:
    field = route_invoice_total(
        raw_value="$21.65",
        amount=21.65,
        currency="USD",
        subtotal=20.0,
        tax=1.65,
        source=field_source(),
        model=model_metadata(),
        confidence=Confidence(raw=0.55, calibrated=0.49, features={}),
    )

    assert field.route_status == "needs_review"
    assert field.validation_failures == []
    assert field.needs_review_reason == "low confidence"


def test_route_invoice_total_auto_accepts_valid_high_confidence_field() -> None:
    field = route_invoice_total(
        raw_value="$21.65",
        amount=21.65,
        currency="USD",
        subtotal=20.0,
        tax=1.65,
        source=field_source(),
        model=model_metadata(),
        confidence=Confidence(raw=0.91, calibrated=0.86, features={}),
    )

    assert field.route_status == "auto_accepted"
    assert field.validation_failures == []
    assert field.needs_review_reason is None
    assert field.is_review_required is False
