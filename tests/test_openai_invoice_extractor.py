from types import SimpleNamespace

import pytest

from evidence_extraction_pipeline.extraction.openai_invoice_extractor import OpenAIInvoiceExtractor
from evidence_extraction_pipeline.parsing import TextParser


class FakeResponses:
    def __init__(self, output_parsed: dict | None = None) -> None:
        self.calls: list[dict] = []
        self.output_parsed = output_parsed or {
            "subtotal": 20.00,
            "tax": 1.65,
            "total": 21.65,
            "currency": "USD",
            "total_quote": "Total Due $21.65",
            "vendor": "TestCorp",
            "vendor_quote": "TestCorp",
            "invoice_number": "INV-1001",
            "invoice_number_quote": "INV-1001",
            "issue_date": "2024-01-15",
            "issue_date_quote": "2024-01-15",
            "due_date": None,
            "due_date_quote": None,
            "confidence": 0.86,
        }

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(output_parsed=self.output_parsed)


class FakeOpenAIClient:
    def __init__(self, output_parsed: dict | None = None) -> None:
        self.responses = FakeResponses(output_parsed)


def test_openai_extractor_uses_responses_api_structured_outputs() -> None:
    client = FakeOpenAIClient()
    artifact = TextParser(parser_version="0.1.0").parse(
        document_version_id="docv_openai",
        text="Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
    )

    fields = OpenAIInvoiceExtractor(
        client=client,
        model="gpt-4.1-mini",
        prompt_hash="sha256:openai-test",
    ).extract(document_version_id="docv_openai", parse_artifact=artifact)

    assert len(fields) >= 1
    field = fields[0]
    assert field.field_path == "invoice.total"
    assert field.value_normalized == {"amount": 21.65, "currency": "USD"}
    assert field.source is not None
    assert field.source.quote == "Total Due $21.65"
    assert field.model.extract_model == "gpt-4.1-mini"
    assert field.model.prompt_hash == "sha256:openai-test"
    assert field.confidence.features["extractor"] == "openai_responses_api"

    request = client.responses.calls[0]
    assert request["model"] == "gpt-4.1-mini"
    assert request["text"]["format"]["type"] == "json_schema"
    assert request["text"]["format"]["strict"] is True
    schema = request["text"]["format"]["schema"]
    assert set(schema["required"]) == set(schema["properties"])
    assert schema["properties"]["vendor"]["type"] == ["string", "null"]
    assert schema["properties"]["due_date_quote"]["type"] == ["string", "null"]
    assert "cites exact quotes" in request["input"][0]["content"]


def test_openai_extractor_skips_optional_null_due_date_but_keeps_required_quoted_fields() -> None:
    client = FakeOpenAIClient()
    artifact = TextParser(parser_version="0.1.0").parse(
        document_version_id="docv_openai",
        text=(
            "TestCorp\n"
            "Invoice INV-1001\n"
            "2024-01-15\n"
            "Subtotal $20.00\n"
            "Tax $1.65\n"
            "Total Due $21.65"
        ),
    )

    fields = OpenAIInvoiceExtractor(
        client=client,
        model="gpt-4.1-mini",
        prompt_hash="sha256:openai-test",
    ).extract(document_version_id="docv_openai", parse_artifact=artifact)

    by_path = {field.field_path: field for field in fields}
    assert set(by_path) == {
        "invoice.total",
        "invoice.vendor",
        "invoice.invoice_number",
        "invoice.issue_date",
    }
    assert by_path["invoice.vendor"].value_normalized == "TestCorp"
    assert by_path["invoice.invoice_number"].source is not None
    assert by_path["invoice.issue_date"].source is not None


def test_openai_extractor_rejects_incomplete_structured_payload() -> None:
    client = FakeOpenAIClient(output_parsed={
        "subtotal": 20.00,
        "tax": 1.65,
        "total": 21.65,
        "currency": "USD",
        "total_quote": "Total Due $21.65",
        "confidence": 0.86,
    })
    artifact = TextParser(parser_version="0.1.0").parse(
        document_version_id="docv_openai",
        text="Subtotal $20.00\nTax $1.65\nTotal Due $21.65",
    )

    with pytest.raises(ValueError, match="missing required keys"):
        OpenAIInvoiceExtractor(
            client=client,
            model="gpt-4.1-mini",
            prompt_hash="sha256:openai-test",
        ).extract(document_version_id="docv_openai", parse_artifact=artifact)
