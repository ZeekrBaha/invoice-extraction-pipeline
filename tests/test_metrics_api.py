from fastapi.testclient import TestClient

from evidence_extraction_pipeline.app import create_app
from evidence_extraction_pipeline.pipeline import PipelineService


def test_get_metrics_costs_returns_total_and_per_run_records() -> None:
    service = PipelineService()
    client = TestClient(create_app(pipeline_service=service))
    created = client.post(
        "/pipeline/text",
        json={
            "tenant_id": "tenant_a",
            "uploaded_by": "user_1",
            "filename": "invoice.txt",
            "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
        },
    ).json()

    response = client.get("/metrics/costs")

    assert response.status_code == 200
    body = response.json()
    assert body["total_cost_usd"] == 0.0
    assert body["records"][0]["extraction_run_id"] == created["extraction_run_id"]
    assert body["records"][0]["model"] == "openai-compatible-stub-invoice-extractor"
    assert body["records"][0]["tokens_input"] > 0
    assert body["records"][0]["tokens_output"] > 0
    assert body["records"][0]["cost_usd"] == 0.0
    assert body["records"][0]["latency_ms"] >= 0
