"""Calibrated confidence and risk-score routing tests."""
from evidence_extraction_pipeline.calibration import (
    RiskFeatures,
    calibrate_confidence,
    compute_brier_score,
    compute_ece,
    compute_risk_score,
    should_auto_accept,
)


def test_risk_score_all_zero_is_zero():
    features = RiskFeatures(
        confidence_calibrated=1.0,
        evidence_missing_or_weak=False,
        validator_failure=False,
    )
    assert compute_risk_score(features) == 0.0


def test_risk_score_low_confidence_raises_score():
    features = RiskFeatures(
        confidence_calibrated=0.0,
        evidence_missing_or_weak=False,
        validator_failure=False,
    )
    score = compute_risk_score(features)
    assert score == 0.35  # only the confidence term contributes


def test_should_auto_accept_low_risk():
    features = RiskFeatures(
        confidence_calibrated=0.95,
        evidence_missing_or_weak=False,
        validator_failure=False,
    )
    accept, reason = should_auto_accept(features)
    assert accept is True
    assert reason is None


def test_should_reject_missing_evidence():
    features = RiskFeatures(
        confidence_calibrated=0.95,
        evidence_missing_or_weak=True,
        validator_failure=False,
    )
    accept, reason = should_auto_accept(features)
    assert accept is False
    assert "evidence" in reason


def test_should_reject_when_critical_validator_failed():
    features = RiskFeatures(
        confidence_calibrated=0.99,
        evidence_missing_or_weak=False,
        validator_failure=False,
    )
    accept, reason = should_auto_accept(features, critical_validator_failed=True)
    assert accept is False


def test_calibrate_confidence_citation_missing_reduces_score():
    score = calibrate_confidence(0.9, citation_present=False, validator_passed=True)
    assert score < 0.9


def test_calibrate_confidence_validator_failed_reduces_score():
    score = calibrate_confidence(0.9, citation_present=True, validator_passed=False)
    assert score < 0.9


def test_ece_perfect_calibration():
    # All predictions 0.8, all correct → perfect calibration (conf == acc)
    preds = [0.8] * 10
    labels = [1] * 8 + [0] * 2
    ece = compute_ece(preds, labels)
    assert ece < 0.05


def test_brier_score_perfect_predictions():
    preds = [1.0] * 5
    labels = [1] * 5
    assert compute_brier_score(preds, labels) == 0.0


def test_brier_score_worst_predictions():
    preds = [1.0] * 5
    labels = [0] * 5
    assert compute_brier_score(preds, labels) == 1.0
