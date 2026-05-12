from evidence_extraction_pipeline.metrics import CostLedger, ExtractionCostRecord
from evidence_extraction_pipeline.pipeline import PipelineService


def test_cost_ledger_records_extraction_metrics_and_cost() -> None:
    ledger = CostLedger()
    record = ExtractionCostRecord(
        extraction_run_id="run_123",
        model="openai-compatible-stub-invoice-extractor",
        tokens_input=120,
        tokens_output=30,
        cost_usd=0.0,
        latency_ms=5,
    )

    ledger.record(record)

    assert ledger.records == [record]
    assert ledger.total_cost_usd() == 0.0


def test_pipeline_records_cost_metric_for_extraction_run() -> None:
    service = PipelineService()

    result = service.process_text_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice.txt",
        text="Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
    )

    assert len(service.cost_ledger.records) == 1
    record = service.cost_ledger.records[0]
    assert record.extraction_run_id == result.extraction_run_id
    assert record.model == "openai-compatible-stub-invoice-extractor"
    assert record.tokens_input > 0
    assert record.tokens_output > 0
    assert record.cost_usd == 0.0
    assert record.latency_ms >= 0
    assert record.tenant_id == "tenant_a"
