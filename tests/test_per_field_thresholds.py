"""Slice 43/44: Per-field thresholds and risk-score-based routing."""
from evidence_extraction_pipeline.field_thresholds import FieldThresholdConfig, get_threshold
from evidence_extraction_pipeline.calibration import RiskFeatures, compute_risk_score, should_auto_accept
from evidence_extraction_pipeline.provenance import Confidence, FieldSource, ModelMetadata
from evidence_extraction_pipeline.routing import route_invoice_total


def _make_source() -> FieldSource:
    return FieldSource(
        document_version_id="docv_1",
        parse_artifact_id="parse_1",
        page_number=1,
        block_id="p1-b1",
        char_start=0,
        char_end=5,
        quote="Total",
    )


def _make_model() -> ModelMetadata:
    return ModelMetadata(extract_model="gpt-4.1-mini", prompt_hash="sha256:abc")


def test_field_threshold_config_default():
    config = FieldThresholdConfig()
    threshold = get_threshold("invoice.total", config)
    assert 0.0 < threshold <= 1.0


def test_field_threshold_config_per_field_override():
    config = FieldThresholdConfig(per_field={"invoice.total": 0.75})
    assert get_threshold("invoice.total", config) == 0.75


def test_field_threshold_config_fallback_to_default():
    config = FieldThresholdConfig(default=0.6, per_field={"invoice.tax": 0.8})
    assert get_threshold("invoice.total", config) == 0.6


def test_route_invoice_total_uses_compute_risk_score():
    """route_invoice_total should reject when risk score >= threshold."""
    confidence = Confidence(raw=0.3, calibrated=0.3, features={})
    field = route_invoice_total(
        raw_value="$100.00",
        amount=100.0,
        currency="USD",
        subtotal=90.0,
        tax=10.0,
        source=_make_source(),
        model=_make_model(),
        confidence=confidence,
    )
    assert field.route_status == "needs_review"


def test_route_invoice_total_auto_accepts_high_confidence():
    """High confidence + valid totals should auto-accept."""
    confidence = Confidence(raw=0.95, calibrated=0.95, features={})
    field = route_invoice_total(
        raw_value="$100.00",
        amount=100.0,
        currency="USD",
        subtotal=90.0,
        tax=10.0,
        source=_make_source(),
        model=_make_model(),
        confidence=confidence,
    )
    assert field.route_status == "auto_accepted"
