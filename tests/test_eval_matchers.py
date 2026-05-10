from evidence_extraction_pipeline.eval.matchers import (
    exact_match,
    invoice_id_match,
    money_match,
    normalize_money,
)


def test_normalize_money_handles_symbols_commas_and_currency_codes() -> None:
    assert normalize_money("$1,200.00") == {"amount": 1200.0, "currency": "USD"}
    assert normalize_money("1200 USD") == {"amount": 1200.0, "currency": "USD"}
    assert normalize_money("USD 1,200") == {"amount": 1200.0, "currency": "USD"}


def test_money_match_compares_normalized_amount_and_currency() -> None:
    assert money_match("$1,200.00", "1200 USD") is True
    assert money_match("USD 1,200", "$1200.00") is True
    assert money_match("$1,200.00", "1201 USD") is False
    assert money_match("$1,200.00", "1200 EUR") is False


def test_invoice_id_match_is_strict_after_safe_whitespace_normalization() -> None:
    assert invoice_id_match(" INV-1001 ", "INV-1001") is True
    assert invoice_id_match("INV-1001", "inv-1001") is False
    assert invoice_id_match("INV-1001", "INV1001") is False


def test_exact_match_preserves_case_and_punctuation() -> None:
    assert exact_match("Acme, Inc.", "Acme, Inc.") is True
    assert exact_match("Acme, Inc.", "Acme Inc") is False
