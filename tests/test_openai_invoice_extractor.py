from types import SimpleNamespace

from evidence_extraction_pipeline.extraction.openai_invoice_extractor import OpenAIInvoiceExtractor
from evidence_extraction_pipeline.parsing import TextParser


class FakeResponses:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            output_parsed={
                "subtotal": 20.00,
                "tax": 1.65,
                "total": 21.65,
                "currency": "USD",
                "total_quote": "Total Due $21.65",
                "confidence": 0.86,
            }
        )


class FakeOpenAIClient:
    def __init__(self) -> None:
        self.responses = FakeResponses()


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

    assert len(fields) == 1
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
    assert request["text"]["format"]["schema"]["required"] == [
        "subtotal",
        "tax",
        "total",
        "currency",
        "total_quote",
        "confidence",
    ]
    assert "Return JSON that cites the exact invoice total quote" in request["input"][0]["content"]

