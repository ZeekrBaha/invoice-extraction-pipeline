"""Evaluation suite with slice metrics and calibration scoring.

Extends the base eval runner with:
- Slice breakdown by schema, field family, layout cluster, OCR quality
- Aggregate F1, precision, recall across multiple eval cases
- ECE and Brier score calibration metrics
- Regression gate checking
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from evidence_extraction_pipeline.calibration import compute_brier_score, compute_ece
from evidence_extraction_pipeline.eval.runner import (
    EvalCase,
    EvalCaseResult,
    FieldEvalResult,
    evaluate_case,
)


SliceKey = Literal["all", "schema", "field_family", "layout_cluster", "source_type"]


@dataclass(frozen=True)
class AggregateMetrics:
    precision: float
    recall: float
    f1: float
    exact_match_rate: float
    document_pass_rate: float
    tp: int
    fp: int
    fn: int
    case_count: int
    field_count: int
    required_field_recall: float = 0.0
    hallucinated_field_rate: float = 0.0


@dataclass(frozen=True)
class CalibrationMetrics:
    ece: float
    brier_score: float
    sample_count: int


@dataclass(frozen=True)
class SliceMetrics:
    slice_name: str
    slice_value: str
    aggregate: AggregateMetrics
    calibration: CalibrationMetrics | None = None


@dataclass(frozen=True)
class EvalSuiteResult:
    overall: AggregateMetrics
    calibration: CalibrationMetrics
    slices: list[SliceMetrics]
    per_field: dict[str, AggregateMetrics]
    regression_gates_passed: bool
    gate_failures: list[str]


@dataclass
class EvalSuite:
    """Runs a list of eval cases and computes aggregate + sliced metrics.

    Parameters
    ----------
    cases : list of EvalCase
    confidence_pairs : list of (predicted_confidence, correct_label) pairs,
        aligned with the predicted_fields across all cases — used for ECE/Brier.
    field_families : mapping from field_path prefix to family name, e.g.
        {"invoice.total": "money", "invoice.date": "date"}
    regression_thresholds : dict of field_path -> minimum acceptable F1
    cost_budget_usd : optional cost budget; gate fails if actual_cost_usd exceeds it
    actual_cost_usd : actual cost of this eval run
    latency_budget_ms : optional latency budget; gate fails if actual_latency_ms exceeds it
    actual_latency_ms : actual latency of this eval run
    """

    cases: list[EvalCase]
    confidence_pairs: list[tuple[float, int]] = field(default_factory=list)
    field_families: dict[str, str] = field(default_factory=dict)
    regression_thresholds: dict[str, float] = field(default_factory=dict)
    cost_budget_usd: float | None = None
    actual_cost_usd: float | None = None
    latency_budget_ms: int | None = None
    actual_latency_ms: int | None = None

    def run(self) -> EvalSuiteResult:
        case_results = [evaluate_case(c) for c in self.cases]
        overall = _aggregate_results(case_results, self.cases)
        calibration = _compute_calibration(self.confidence_pairs)
        per_field = _per_field_metrics(case_results)
        slices = self._compute_slices(case_results)
        _, gate_failures = self._check_regression_gates(per_field)
        self._check_budget_gates(gate_failures)
        return EvalSuiteResult(
            overall=overall,
            calibration=calibration,
            slices=slices,
            per_field=per_field,
            regression_gates_passed=len(gate_failures) == 0,
            gate_failures=gate_failures,
        )

    def _check_budget_gates(self, failures: list[str]) -> None:
        if self.cost_budget_usd is not None and self.actual_cost_usd is not None:
            if self.actual_cost_usd > self.cost_budget_usd:
                failures.append(
                    f"cost gate: actual ${self.actual_cost_usd:.4f} > budget ${self.cost_budget_usd:.4f}"
                )
        if self.latency_budget_ms is not None and self.actual_latency_ms is not None:
            if self.actual_latency_ms > self.latency_budget_ms:
                failures.append(
                    f"latency gate: actual {self.actual_latency_ms}ms > budget {self.latency_budget_ms}ms"
                )

    def _compute_slices(self, case_results: list[EvalCaseResult]) -> list[SliceMetrics]:
        slices: list[SliceMetrics] = []
        # Slice by field family
        family_groups: dict[str, list[FieldEvalResult]] = {}
        for cr in case_results:
            for fr in cr.field_results:
                family = self.field_families.get(fr.field_path, "other")
                family_groups.setdefault(family, []).append(fr)
        for family, results in sorted(family_groups.items()):
            agg = _aggregate_field_results(results, case_count=len(case_results))
            slices.append(
                SliceMetrics(
                    slice_name="field_family",
                    slice_value=family,
                    aggregate=agg,
                )
            )
        return slices

    def _check_regression_gates(
        self, per_field: dict[str, AggregateMetrics]
    ) -> tuple[bool, list[str]]:
        failures: list[str] = []
        for field_path, threshold in self.regression_thresholds.items():
            metrics = per_field.get(field_path)
            if metrics is None:
                failures.append(f"{field_path}: not found in results (threshold {threshold:.2f})")
                continue
            if metrics.f1 < threshold:
                failures.append(
                    f"{field_path}: F1={metrics.f1:.3f} below threshold {threshold:.2f}"
                )
        return len(failures) == 0, failures


def _precision_recall_f1(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0
    return precision, recall, f1


def _aggregate_field_results(
    field_results: list[FieldEvalResult],
    case_count: int,
) -> AggregateMetrics:
    tp = sum(r.true_positive for r in field_results)
    fp = sum(r.false_positive for r in field_results)
    fn = sum(r.false_negative for r in field_results)
    exact = sum(1 for r in field_results if r.normalized_match)
    precision, recall, f1 = _precision_recall_f1(tp, fp, fn)
    return AggregateMetrics(
        precision=round(precision, 4),
        recall=round(recall, 4),
        f1=round(f1, 4),
        exact_match_rate=round(exact / len(field_results), 4) if field_results else 0.0,
        document_pass_rate=0.0,
        tp=tp,
        fp=fp,
        fn=fn,
        case_count=case_count,
        field_count=len(field_results),
    )


def _aggregate_results(
    case_results: list[EvalCaseResult],
    cases: list[EvalCase] | None = None,
) -> AggregateMetrics:
    all_field_results = [fr for cr in case_results for fr in cr.field_results]
    tp = sum(r.true_positive for r in all_field_results)
    fp = sum(r.false_positive for r in all_field_results)
    fn = sum(r.false_negative for r in all_field_results)
    exact = sum(1 for r in all_field_results if r.normalized_match)
    passes = sum(
        1 for cr in case_results if all(r.true_positive == 1 for r in cr.field_results)
    )
    precision, recall, f1 = _precision_recall_f1(tp, fp, fn)

    # Required field recall: gold fields that were predicted (TP / total gold)
    total_gold = tp + fn
    required_field_recall = round(tp / total_gold, 4) if total_gold > 0 else 1.0

    # Hallucinated field rate: predicted fields not in gold (FP / total predicted)
    total_predicted = tp + fp
    hallucinated_field_rate = round(fp / total_predicted, 4) if total_predicted > 0 else 0.0

    return AggregateMetrics(
        precision=round(precision, 4),
        recall=round(recall, 4),
        f1=round(f1, 4),
        exact_match_rate=round(exact / len(all_field_results), 4) if all_field_results else 0.0,
        document_pass_rate=round(passes / len(case_results), 4) if case_results else 0.0,
        tp=tp,
        fp=fp,
        fn=fn,
        case_count=len(case_results),
        field_count=len(all_field_results),
        required_field_recall=required_field_recall,
        hallucinated_field_rate=hallucinated_field_rate,
    )


def _per_field_metrics(case_results: list[EvalCaseResult]) -> dict[str, AggregateMetrics]:
    by_path: dict[str, list[FieldEvalResult]] = {}
    for cr in case_results:
        for fr in cr.field_results:
            by_path.setdefault(fr.field_path, []).append(fr)
    return {
        path: _aggregate_field_results(results, case_count=len(case_results))
        for path, results in sorted(by_path.items())
    }


def _compute_calibration(pairs: list[tuple[float, int]]) -> CalibrationMetrics:
    if not pairs:
        return CalibrationMetrics(ece=0.0, brier_score=0.0, sample_count=0)
    preds = [p for p, _ in pairs]
    labels = [y for _, y in pairs]
    return CalibrationMetrics(
        ece=round(compute_ece(preds, labels), 4),
        brier_score=round(compute_brier_score(preds, labels), 4),
        sample_count=len(pairs),
    )
