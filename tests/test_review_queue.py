from evidence_extraction_pipeline.provenance import Confidence, FieldSource, ModelMetadata
from evidence_extraction_pipeline.review_queue import ReviewQueueService
from evidence_extraction_pipeline.routing import route_invoice_total


def field_source() -> FieldSource:
    return FieldSource(
        document_version_id="docv_123",
        parse_artifact_id="parse_456",
        page_number=1,
        block_id="p1-b2",
        char_start=18,
        char_end=30,
        quote="Total Due $99.00",
    )


def model_metadata() -> ModelMetadata:
    return ModelMetadata(
        extract_model="gpt-4.1-mini",
        verify_model="gpt-4.1-mini",
        prompt_hash="sha256:abc123",
        few_shot_ids=[],
    )


def test_needs_review_field_creates_pending_review_queue_item() -> None:
    field = route_invoice_total(
        raw_value="$99.00",
        amount=99.0,
        currency="USD",
        subtotal=20.0,
        tax=1.65,
        source=field_source(),
        model=model_metadata(),
        confidence=Confidence(raw=0.91, calibrated=0.86, features={}),
    )
    service = ReviewQueueService()

    item = service.enqueue_if_needed(
        tenant_id="tenant_a",
        extraction_run_id="run_123",
        fields=[field],
    )

    assert item is not None
    assert item.tenant_id == "tenant_a"
    assert item.extraction_run_id == "run_123"
    assert item.status == "pending"
    assert item.field_paths == ["invoice.total"]
    assert item.priority == 10
    assert item.needs_review_reasons == {
        "invoice.total": "validation failed",
    }


def test_auto_accepted_fields_do_not_create_review_queue_item() -> None:
    field = route_invoice_total(
        raw_value="$21.65",
        amount=21.65,
        currency="USD",
        subtotal=20.0,
        tax=1.65,
        source=field_source(),
        model=model_metadata(),
        confidence=Confidence(raw=0.91, calibrated=0.86, features={}),
    )
    service = ReviewQueueService()

    item = service.enqueue_if_needed(
        tenant_id="tenant_a",
        extraction_run_id="run_123",
        fields=[field],
    )

    assert item is None
    assert service.items == []


def test_low_confidence_review_queue_priority_is_lower_than_validation_failure() -> None:
    field = route_invoice_total(
        raw_value="$21.65",
        amount=21.65,
        currency="USD",
        subtotal=20.0,
        tax=1.65,
        source=field_source(),
        model=model_metadata(),
        confidence=Confidence(raw=0.55, calibrated=0.49, features={}),
    )
    service = ReviewQueueService()

    item = service.enqueue_if_needed(
        tenant_id="tenant_a",
        extraction_run_id="run_123",
        fields=[field],
    )

    assert item is not None
    assert item.priority == 5
    assert item.needs_review_reasons == {
        "invoice.total": "low confidence",
    }
