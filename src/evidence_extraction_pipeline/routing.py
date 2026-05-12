from dataclasses import dataclass

from evidence_extraction_pipeline.calibration import RiskFeatures, should_auto_accept
from evidence_extraction_pipeline.field_thresholds import FieldThresholdConfig, get_threshold
from evidence_extraction_pipeline.provenance import (
    Confidence,
    ExtractedField,
    FieldSource,
    ModelMetadata,
)


@dataclass(frozen=True)
class InvoiceValidationResult:
    passed: bool
    failures: list[str]


def validate_invoice_totals(*, subtotal: float, tax: float, total: float) -> InvoiceValidationResult:
    expected = round(subtotal + tax, 2)
    actual = round(total, 2)
    if abs(expected - actual) > 0.01:
        return InvoiceValidationResult(
            passed=False,
            failures=["subtotal + tax must equal total"],
        )
    return InvoiceValidationResult(passed=True, failures=[])


_DEFAULT_THRESHOLD_CONFIG = FieldThresholdConfig(default=0.5)


def route_invoice_total(
    *,
    raw_value: str,
    amount: float,
    currency: str,
    subtotal: float,
    tax: float,
    source: FieldSource,
    model: ModelMetadata,
    confidence: Confidence,
    confidence_threshold: float | None = None,
    threshold_config: FieldThresholdConfig | None = None,
) -> ExtractedField:
    validation = validate_invoice_totals(subtotal=subtotal, tax=tax, total=amount)
    config = threshold_config or _DEFAULT_THRESHOLD_CONFIG
    effective_threshold = (
        confidence_threshold
        if confidence_threshold is not None
        else get_threshold("invoice.total", config)
    )
    features = RiskFeatures(
        confidence_calibrated=confidence.calibrated,
        evidence_missing_or_weak=(source is None),
        validator_failure=not validation.passed,
    )
    needs_review_reasons: list[str] = []
    if not validation.passed:
        needs_review_reasons.append("validation failed")
    if confidence.calibrated < effective_threshold:
        needs_review_reasons.append("low confidence")
    elif not needs_review_reasons:
        accept, _ = should_auto_accept(features, risk_threshold=0.35)
        if not accept:
            needs_review_reasons.append("low confidence")

    route_status = "needs_review" if needs_review_reasons else "auto_accepted"
    needs_review_reason = "; ".join(needs_review_reasons) or None

    return ExtractedField(
        field_path="invoice.total",
        value_raw=raw_value,
        value_normalized={"amount": amount, "currency": currency},
        schema_type="invoice",
        schema_version="1.0.0",
        source=source,
        model=model,
        confidence=confidence,
        validation_failures=validation.failures,
        route_status=route_status,
        needs_review_reason=needs_review_reason,
    )


def route_generic_field(
    *,
    field_path: str,
    raw_value: str,
    normalized_value: object,
    source: FieldSource | None,
    model: ModelMetadata,
    confidence: Confidence,
    required: bool = False,
    confidence_threshold: float | None = None,
    threshold_config: FieldThresholdConfig | None = None,
) -> ExtractedField:
    config = threshold_config or _DEFAULT_THRESHOLD_CONFIG
    effective_threshold = (
        confidence_threshold
        if confidence_threshold is not None
        else get_threshold(field_path, config)
    )
    features = RiskFeatures(
        confidence_calibrated=confidence.calibrated,
        evidence_missing_or_weak=(source is None),
        validator_failure=False,
    )
    needs_review_reasons: list[str] = []
    if required and source is None:
        needs_review_reasons.append("missing required field evidence")
    if confidence.calibrated < effective_threshold:
        needs_review_reasons.append("low confidence")
    elif not needs_review_reasons:
        accept, _ = should_auto_accept(features, risk_threshold=0.35)
        if not accept:
            needs_review_reasons.append("low confidence")

    route_status = "needs_review" if needs_review_reasons else "auto_accepted"
    needs_review_reason = "; ".join(needs_review_reasons) or None

    return ExtractedField(
        field_path=field_path,
        value_raw=raw_value,
        value_normalized=normalized_value,
        schema_type="invoice",
        schema_version="1.0.0",
        source=source,
        model=model,
        confidence=confidence,
        validation_failures=[],
        route_status=route_status,
        needs_review_reason=needs_review_reason,
    )
