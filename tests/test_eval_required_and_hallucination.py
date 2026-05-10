"""Slice 46: required_field_recall and hallucinated_field_rate in EvalSuite."""
from evidence_extraction_pipeline.eval.runner import EvalCase, GoldField, PredictedField
from evidence_extraction_pipeline.eval.suite import EvalSuite


def test_required_field_recall_all_present():
    case = EvalCase(
        document_version_id="doc-1",
        gold_fields=[
            GoldField(field_path="invoice.total", value="$100.00", matcher="money"),
            GoldField(field_path="invoice.date", value="2024-01-01", matcher="exact"),
        ],
        predicted_fields=[
            PredictedField(field_path="invoice.total", value="100 USD"),
            PredictedField(field_path="invoice.date", value="2024-01-01"),
        ],
    )
    suite = EvalSuite(cases=[case])
    result = suite.run()
    assert result.overall.required_field_recall == 1.0


def test_required_field_recall_missing_field():
    case = EvalCase(
        document_version_id="doc-1",
        gold_fields=[
            GoldField(field_path="invoice.total", value="$100.00", matcher="money"),
            GoldField(field_path="invoice.date", value="2024-01-01", matcher="exact"),
        ],
        predicted_fields=[
            PredictedField(field_path="invoice.total", value="100 USD"),
            # invoice.date missing
        ],
    )
    suite = EvalSuite(cases=[case])
    result = suite.run()
    assert result.overall.required_field_recall == 0.5


def test_hallucinated_field_rate_no_hallucinations():
    case = EvalCase(
        document_version_id="doc-1",
        gold_fields=[GoldField(field_path="invoice.total", value="$100.00", matcher="money")],
        predicted_fields=[PredictedField(field_path="invoice.total", value="100 USD")],
    )
    suite = EvalSuite(cases=[case])
    result = suite.run()
    assert result.overall.hallucinated_field_rate == 0.0


def test_hallucinated_field_rate_with_extra_prediction():
    case = EvalCase(
        document_version_id="doc-1",
        gold_fields=[GoldField(field_path="invoice.total", value="$100.00", matcher="money")],
        predicted_fields=[
            PredictedField(field_path="invoice.total", value="100 USD"),
            PredictedField(field_path="invoice.vendor", value="ACME"),  # hallucinated
        ],
    )
    suite = EvalSuite(cases=[case])
    result = suite.run()
    assert result.overall.hallucinated_field_rate > 0.0
