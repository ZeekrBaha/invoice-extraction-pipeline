"""Eval suite — aggregate metrics, slice metrics, calibration, regression gates."""
from evidence_extraction_pipeline.eval.runner import EvalCase, GoldField, PredictedField
from evidence_extraction_pipeline.eval.suite import EvalSuite


def _make_case(doc_id: str, gold_value: str, predicted_value: str, field: str = "invoice.total") -> EvalCase:
    return EvalCase(
        document_version_id=doc_id,
        gold_fields=[GoldField(field_path=field, value=gold_value, matcher="money")],
        predicted_fields=[PredictedField(field_path=field, value=predicted_value)],
    )


def test_aggregate_f1_all_correct():
    cases = [_make_case(f"doc-{i}", "$1,200.00", "1200 USD") for i in range(5)]
    suite = EvalSuite(cases=cases)
    result = suite.run()
    assert result.overall.f1 == 1.0
    assert result.overall.precision == 1.0
    assert result.overall.recall == 1.0


def test_aggregate_f1_all_wrong():
    cases = [_make_case(f"doc-{i}", "$1,200.00", "$999.00") for i in range(3)]
    suite = EvalSuite(cases=cases)
    result = suite.run()
    assert result.overall.f1 == 0.0


def test_document_pass_rate_computed():
    cases = [
        _make_case("doc-1", "$100.00", "100 USD"),
        _make_case("doc-2", "$200.00", "$999.00"),  # wrong
    ]
    suite = EvalSuite(cases=cases)
    result = suite.run()
    assert result.overall.document_pass_rate == 0.5


def test_per_field_metrics_keyed_by_path():
    cases = [_make_case("doc-1", "$100.00", "100 USD", field="invoice.total")]
    suite = EvalSuite(cases=cases)
    result = suite.run()
    assert "invoice.total" in result.per_field


def test_slice_metrics_by_field_family():
    cases = [
        _make_case("doc-1", "$100.00", "100 USD", field="invoice.total"),
        EvalCase(
            document_version_id="doc-2",
            gold_fields=[GoldField(field_path="invoice.date", value="2024-01-01", matcher="exact")],
            predicted_fields=[PredictedField(field_path="invoice.date", value="2024-01-01")],
        ),
    ]
    suite = EvalSuite(
        cases=cases,
        field_families={"invoice.total": "money", "invoice.date": "date"},
    )
    result = suite.run()
    slice_names = {s.slice_value for s in result.slices}
    assert "money" in slice_names
    assert "date" in slice_names


def test_regression_gate_fails_below_threshold():
    cases = [_make_case(f"doc-{i}", "$100.00", "$999.00") for i in range(5)]  # all wrong
    suite = EvalSuite(
        cases=cases,
        regression_thresholds={"invoice.total": 0.80},
    )
    result = suite.run()
    assert result.regression_gates_passed is False
    assert any("invoice.total" in f for f in result.gate_failures)


def test_regression_gate_passes_above_threshold():
    cases = [_make_case(f"doc-{i}", "$100.00", "100 USD") for i in range(5)]  # all correct
    suite = EvalSuite(
        cases=cases,
        regression_thresholds={"invoice.total": 0.80},
    )
    result = suite.run()
    assert result.regression_gates_passed is True


def test_calibration_metrics_computed():
    cases = [_make_case("doc-1", "$100.00", "100 USD")]
    confidence_pairs = [(0.9, 1), (0.8, 1), (0.6, 0), (0.7, 1)]
    suite = EvalSuite(cases=cases, confidence_pairs=confidence_pairs)
    result = suite.run()
    assert result.calibration.sample_count == 4
    assert 0.0 <= result.calibration.ece <= 1.0
    assert 0.0 <= result.calibration.brier_score <= 1.0
