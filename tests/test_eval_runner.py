from evidence_extraction_pipeline.eval.runner import (
    EvalCase,
    GoldField,
    PredictedField,
    evaluate_case,
)


def test_evaluate_case_scores_money_match_true_positive() -> None:
    case = EvalCase(
        document_version_id="docv_123",
        gold_fields=[
            GoldField(field_path="invoice.total", value="1200 USD", matcher="money"),
        ],
        predicted_fields=[
            PredictedField(field_path="invoice.total", value="$1,200.00"),
        ],
    )

    result = evaluate_case(case)

    assert result.document_version_id == "docv_123"
    assert len(result.field_results) == 1
    field = result.field_results[0]
    assert field.field_path == "invoice.total"
    assert field.true_positive == 1
    assert field.false_positive == 0
    assert field.false_negative == 0
    assert field.normalized_match is True


def test_evaluate_case_scores_wrong_invoice_id_as_fp_and_fn() -> None:
    case = EvalCase(
        document_version_id="docv_123",
        gold_fields=[
            GoldField(field_path="invoice.invoice_number", value="INV-1001", matcher="invoice_id"),
        ],
        predicted_fields=[
            PredictedField(field_path="invoice.invoice_number", value="inv-1001"),
        ],
    )

    result = evaluate_case(case)

    field = result.field_results[0]
    assert field.true_positive == 0
    assert field.false_positive == 1
    assert field.false_negative == 1
    assert field.normalized_match is False


def test_evaluate_case_scores_missing_required_field_as_false_negative() -> None:
    case = EvalCase(
        document_version_id="docv_123",
        gold_fields=[
            GoldField(field_path="invoice.total", value="1200 USD", matcher="money"),
        ],
        predicted_fields=[],
    )

    result = evaluate_case(case)

    field = result.field_results[0]
    assert field.true_positive == 0
    assert field.false_positive == 0
    assert field.false_negative == 1
    assert field.normalized_match is False


def test_evaluate_case_scores_extra_prediction_as_false_positive() -> None:
    case = EvalCase(
        document_version_id="docv_123",
        gold_fields=[],
        predicted_fields=[
            PredictedField(field_path="invoice.total", value="$1,200.00"),
        ],
    )

    result = evaluate_case(case)

    field = result.field_results[0]
    assert field.field_path == "invoice.total"
    assert field.true_positive == 0
    assert field.false_positive == 1
    assert field.false_negative == 0
    assert field.normalized_match is False
