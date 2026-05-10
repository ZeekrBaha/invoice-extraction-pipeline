"""Slice 47: Line-item row F1 with Hungarian matching."""
from evidence_extraction_pipeline.eval.row_matching import (
    LineItem,
    compute_row_f1,
)


def test_perfect_match():
    gold = [
        LineItem(description="Widget A", quantity=2, unit_price=10.0, total=20.0),
        LineItem(description="Widget B", quantity=1, unit_price=5.0, total=5.0),
    ]
    predicted = [
        LineItem(description="Widget A", quantity=2, unit_price=10.0, total=20.0),
        LineItem(description="Widget B", quantity=1, unit_price=5.0, total=5.0),
    ]
    result = compute_row_f1(gold=gold, predicted=predicted)
    assert result.f1 == 1.0
    assert result.precision == 1.0
    assert result.recall == 1.0


def test_no_match():
    gold = [LineItem(description="Widget A", quantity=1, unit_price=10.0, total=10.0)]
    predicted = [LineItem(description="Widget Z", quantity=99, unit_price=999.0, total=9999.0)]
    result = compute_row_f1(gold=gold, predicted=predicted, match_threshold=0.9)
    assert result.f1 == 0.0


def test_partial_match():
    gold = [
        LineItem(description="Widget A", quantity=2, unit_price=10.0, total=20.0),
        LineItem(description="Widget B", quantity=1, unit_price=5.0, total=5.0),
    ]
    predicted = [
        LineItem(description="Widget A", quantity=2, unit_price=10.0, total=20.0),
    ]
    result = compute_row_f1(gold=gold, predicted=predicted)
    assert 0.0 < result.f1 < 1.0
    assert result.recall < 1.0


def test_reordered_rows_matched_correctly():
    gold = [
        LineItem(description="Widget A", quantity=2, unit_price=10.0, total=20.0),
        LineItem(description="Widget B", quantity=1, unit_price=5.0, total=5.0),
    ]
    predicted = [
        LineItem(description="Widget B", quantity=1, unit_price=5.0, total=5.0),
        LineItem(description="Widget A", quantity=2, unit_price=10.0, total=20.0),
    ]
    result = compute_row_f1(gold=gold, predicted=predicted)
    assert result.f1 == 1.0


def test_empty_gold_and_predicted():
    result = compute_row_f1(gold=[], predicted=[])
    assert result.f1 == 1.0


def test_empty_predicted():
    gold = [LineItem(description="Widget A", quantity=1, unit_price=10.0, total=10.0)]
    result = compute_row_f1(gold=gold, predicted=[])
    assert result.f1 == 0.0
