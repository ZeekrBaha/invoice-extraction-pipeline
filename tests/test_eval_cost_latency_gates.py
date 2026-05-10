"""Slice 48: Cost and latency regression gates in EvalSuite."""
from evidence_extraction_pipeline.eval.runner import EvalCase, GoldField, PredictedField
from evidence_extraction_pipeline.eval.suite import EvalSuite


def _case(doc_id: str) -> EvalCase:
    return EvalCase(
        document_version_id=doc_id,
        gold_fields=[GoldField(field_path="invoice.total", value="$100.00", matcher="money")],
        predicted_fields=[PredictedField(field_path="invoice.total", value="100 USD")],
    )


def test_cost_gate_passes_when_under_budget():
    suite = EvalSuite(
        cases=[_case("doc-1")],
        cost_budget_usd=1.0,
        actual_cost_usd=0.01,
    )
    result = suite.run()
    assert result.regression_gates_passed is True


def test_cost_gate_fails_when_over_budget():
    suite = EvalSuite(
        cases=[_case("doc-1")],
        cost_budget_usd=0.001,
        actual_cost_usd=0.50,
    )
    result = suite.run()
    assert result.regression_gates_passed is False
    assert any("cost" in f.lower() for f in result.gate_failures)


def test_latency_gate_passes_when_under_budget():
    suite = EvalSuite(
        cases=[_case("doc-1")],
        latency_budget_ms=5000,
        actual_latency_ms=100,
    )
    result = suite.run()
    assert result.regression_gates_passed is True


def test_latency_gate_fails_when_over_budget():
    suite = EvalSuite(
        cases=[_case("doc-1")],
        latency_budget_ms=100,
        actual_latency_ms=5000,
    )
    result = suite.run()
    assert result.regression_gates_passed is False
    assert any("latency" in f.lower() for f in result.gate_failures)
