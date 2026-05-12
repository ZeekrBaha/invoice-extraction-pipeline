from evidence_extraction_pipeline.pipeline import PipelineService


def test_pipeline_service_processes_valid_invoice_to_accepted_result() -> None:
    service = PipelineService()

    result = service.process_text_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice.txt",
        text="Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
    )

    assert result.status == "accepted"
    assert result.document_version_id
    assert result.extraction_run_id
    assert result.extracted_field_count >= 1
    assert result.review_queue_item_id is None
    fields = service.repository.get_extracted_fields(result.extraction_run_id)
    total_fields = [f for f in fields if f.field_path == "invoice.total"]
    assert total_fields[0].route_status == "auto_accepted"
    run = service.repository.get_extraction_run(result.extraction_run_id)
    assert run is not None
    assert run.tokens["input"] > 0
    assert run.tokens["output"] >= 12
    assert run.tokens["cached_input"] == 0
    assert run.tokens["retry_count"] == 0
    assert run.cost_usd == 0.0
    assert run.latency_ms is not None


def test_pipeline_service_processes_invalid_invoice_to_review_queue() -> None:
    service = PipelineService()

    result = service.process_text_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice.txt",
        text="Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $99.00",
    )

    assert result.status == "queued_for_review"
    assert result.document_version_id
    assert result.extraction_run_id
    assert result.extracted_field_count >= 1
    assert result.review_queue_item_id == service.review_queue.items[0].id
    assert "invoice.total" in service.review_queue.items[0].field_paths


def test_pipeline_service_accepted_run_after_queued_run_is_not_marked_queued() -> None:
    service = PipelineService()
    queued = service.process_text_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice-review.txt",
        text="Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $99.00",
    )

    accepted = service.process_text_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice-good.txt",
        text="Invoice INV-1002\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
    )

    assert queued.status == "queued_for_review"
    assert accepted.status == "accepted"
    assert accepted.review_queue_item_id is None
