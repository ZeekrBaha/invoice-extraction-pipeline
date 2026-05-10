"""Confidence calibration and risk-score routing.

Implements the routing formula from the PDF spec (§8):
  risk = 0.35*(1-conf) + 0.20*evidence_missing + 0.15*validator_fail
       + 0.10*judge_disagree + 0.10*high_impact + 0.10*ood_signal

Also exposes ECE and Brier score computation for eval harness.
"""
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RiskFeatures:
    confidence_calibrated: float
    evidence_missing_or_weak: bool
    validator_failure: bool
    judge_disagreement: float = 0.0
    high_business_impact: bool = False
    out_of_distribution_signal: bool = False


def compute_risk_score(features: RiskFeatures) -> float:
    return (
        0.35 * (1.0 - features.confidence_calibrated)
        + 0.20 * float(features.evidence_missing_or_weak)
        + 0.15 * float(features.validator_failure)
        + 0.10 * features.judge_disagreement
        + 0.10 * float(features.high_business_impact)
        + 0.10 * float(features.out_of_distribution_signal)
    )


def should_auto_accept(
    features: RiskFeatures,
    *,
    risk_threshold: float = 0.35,
    critical_validator_failed: bool = False,
) -> tuple[bool, str | None]:
    """Return (accept, reason) where reason is None iff accept is True."""
    if critical_validator_failed:
        return False, "critical validator failed"
    if features.evidence_missing_or_weak:
        return False, "evidence missing or weak"
    risk = compute_risk_score(features)
    if risk >= risk_threshold:
        return False, f"risk score {risk:.3f} >= threshold {risk_threshold}"
    return True, None


def compute_ece(
    predictions: list[float],
    labels: list[int],
    n_bins: int = 10,
) -> float:
    """Expected Calibration Error — lower is better (0 = perfect calibration)."""
    if not predictions:
        return 0.0
    bin_size = 1.0 / n_bins
    total = len(predictions)
    ece = 0.0
    for b in range(n_bins):
        lo = b * bin_size
        hi = lo + bin_size
        in_bin = [
            (p, y)
            for p, y in zip(predictions, labels)
            if lo <= p < hi or (b == n_bins - 1 and p == 1.0)
        ]
        if not in_bin:
            continue
        acc = sum(y for _, y in in_bin) / len(in_bin)
        conf = sum(p for p, _ in in_bin) / len(in_bin)
        ece += (len(in_bin) / total) * abs(acc - conf)
    return ece


def compute_brier_score(predictions: list[float], labels: list[int]) -> float:
    """Mean squared error between predicted probabilities and binary outcomes."""
    if not predictions:
        return 0.0
    return sum((p - y) ** 2 for p, y in zip(predictions, labels)) / len(predictions)


def calibrate_confidence(
    raw_score: float,
    *,
    field_error_prior: float = 0.0,
    citation_present: bool = True,
    validator_passed: bool = True,
    ocr_confidence: float | None = None,
) -> float:
    """Simple feature-weighted calibration returning a score in [0, 1].

    In production this would be replaced by a learned isotonic regression
    or Platt scaling model trained on correction outcomes per field family.
    """
    adjusted = raw_score
    if not citation_present:
        adjusted *= 0.70
    if not validator_passed:
        adjusted *= 0.60
    if ocr_confidence is not None:
        adjusted = 0.80 * adjusted + 0.20 * ocr_confidence
    if field_error_prior > 0:
        adjusted *= max(0.0, 1.0 - field_error_prior)
    return round(min(1.0, max(0.0, adjusted)), 4)


def build_confidence_features(
    raw_score: float,
    *,
    citation_present: bool,
    validator_passed: bool,
    ocr_confidence: float | None = None,
    judge_agreement: float = 1.0,
    retrieval_support: bool = False,
    field_error_prior: float = 0.0,
) -> dict[str, Any]:
    return {
        "citation_present": citation_present,
        "validator_passed": validator_passed,
        "ocr_confidence": ocr_confidence,
        "judge_agreement": judge_agreement,
        "retrieval_support": retrieval_support,
        "field_error_prior": field_error_prior,
        "raw_model_score": raw_score,
    }
