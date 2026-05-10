from evidence_extraction_pipeline.pipeline import PipelineService


def test_pipeline_uses_promoted_correction_as_trusted_patch_in_future_extraction() -> None:
    service = PipelineService()
    first = service.process_text_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice.txt",
        text="Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $99.00",
    )
    correction = service.record_review_edit(
        tenant_id="tenant_a",
        extraction_run_id=first.extraction_run_id,
        field_path="invoice.total",
        corrected_value={"amount": 21.65, "currency": "USD"},
        reviewer_id="reviewer_1",
        reason_code="wrong_field",
    )
    service.promote_correction(correction.id, promotion_status="trusted_patch")

    second = service.process_text_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="invoice-2.txt",
        text="Invoice INV-1002\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
    )

    field = service.repository.get_extracted_fields(second.extraction_run_id)[0]
    assert field.model.few_shot_ids == [correction.id]
    assert field.confidence.features["trusted_patch_count"] == 1
