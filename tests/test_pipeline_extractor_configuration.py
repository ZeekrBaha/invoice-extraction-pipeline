from evidence_extraction_pipeline.extraction.openai_invoice_extractor import OpenAIInvoiceExtractor
from evidence_extraction_pipeline.pipeline import PipelineService


class FakeExtractor:
    extract_model = "gpt-fake"

    def extract(self, *, document_version_id, parse_artifact):
        return []


class FakeResponses:
    def create(self, **kwargs):
        class Response:
            output_parsed = {
                "subtotal": 20.00,
                "tax": 1.65,
                "total": 21.65,
                "currency": "USD",
                "total_quote": "Total Due $21.65",
                "confidence": 0.88,
            }

        return Response()


class FakeOpenAIClient:
    responses = FakeResponses()


def test_pipeline_can_run_with_openai_extractor_and_records_openai_model() -> None:
    service = PipelineService(
        extractor=OpenAIInvoiceExtractor(
            client=FakeOpenAIClient(),
            model="gpt-4.1-mini",
            prompt_hash="sha256:openai-test",
        )
    )

    result = service.process_text_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice.txt",
        text="Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
    )

    assert result.status == "accepted"
    assert service.cost_ledger.records[0].model == "gpt-4.1-mini"


def test_pipeline_from_environment_selects_openai_provider(monkeypatch) -> None:
    monkeypatch.setenv("EXTRACTION_PROVIDER", "openai")
    monkeypatch.setattr(
        OpenAIInvoiceExtractor,
        "from_environment",
        classmethod(lambda cls: FakeExtractor()),
    )

    service = PipelineService.from_environment()

    assert service.extractor.extract_model == "gpt-fake"
