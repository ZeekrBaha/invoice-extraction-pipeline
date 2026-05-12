"""Slice 45: OpenAI extractor must pass temperature=0 and store=False."""
from unittest.mock import MagicMock, call, patch
from evidence_extraction_pipeline.extraction.openai_invoice_extractor import OpenAIInvoiceExtractor
from evidence_extraction_pipeline.parsing import ParseArtifact, TextBlock


def _make_artifact(text: str) -> ParseArtifact:
    block = TextBlock(
        block_id="p1-b1",
        page_number=1,
        text=text,
        char_start=0,
        char_end=len(text),
        reading_order=1,
    )
    return ParseArtifact(
        document_version_id="docv_1",
        parser_name="text",
        parser_version="0.1.0",
        page_count=1,
        ocr_used=False,
        blocks=[block],
    )


def test_openai_extractor_passes_temperature_zero_and_store_false():
    mock_client = MagicMock()
    mock_response = MagicMock(spec=["output_text"])
    mock_response.output_text = (
        '{"vendor": null, "invoice_number": null, "issue_date": null, "due_date": null, '
        '"subtotal": 20.0, "tax": 1.65, "total": 21.65, "currency": "USD", '
        '"total_quote": "Total Due $21.65", "vendor_quote": null, '
        '"invoice_number_quote": null, "issue_date_quote": null, '
        '"due_date_quote": null, "confidence": 0.95}'
    )
    mock_client.responses.create.return_value = mock_response

    extractor = OpenAIInvoiceExtractor(
        client=mock_client,
        model="gpt-4.1-mini",
    )
    artifact = _make_artifact("Subtotal $20.00\nTax $1.65\nTotal Due $21.65")
    extractor.extract(document_version_id="docv_1", parse_artifact=artifact)

    assert mock_client.responses.create.called
    kwargs = mock_client.responses.create.call_args.kwargs
    assert kwargs.get("temperature") == 0
    assert kwargs.get("store") is False
