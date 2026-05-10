import pytest
from pydantic import ValidationError

from evidence_extraction_pipeline.schemas.invoice import Invoice


def valid_invoice_payload() -> dict:
    return {
        "vendor": "Acme Supply Co.",
        "invoice_number": "INV-1001",
        "issue_date": "2026-05-01",
        "due_date": "2026-05-31",
        "line_items": [
            {
                "description": "Widget",
                "qty": 2,
                "unit_price": 10.0,
                "total": 20.0,
            }
        ],
        "subtotal": 20.0,
        "tax": 1.65,
        "total": 21.65,
        "currency": "USD",
        "payment_terms": "Net 30",
    }


def test_valid_invoice_payload_is_accepted() -> None:
    invoice = Invoice.model_validate(valid_invoice_payload())

    assert invoice.schema_version == "1.0.0"
    assert invoice.currency == "USD"
    assert invoice.total == 21.65


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("currency", "usd"),
        ("subtotal", -1.0),
        ("total", -1.0),
    ],
)
def test_invoice_rejects_invalid_currency_and_negative_money(field: str, value: object) -> None:
    payload = valid_invoice_payload()
    payload[field] = value

    with pytest.raises(ValidationError):
        Invoice.model_validate(payload)


def test_invoice_rejects_total_that_does_not_match_subtotal_plus_tax() -> None:
    payload = valid_invoice_payload()
    payload["total"] = 99.0

    with pytest.raises(ValidationError, match="subtotal \\+ tax"):
        Invoice.model_validate(payload)
