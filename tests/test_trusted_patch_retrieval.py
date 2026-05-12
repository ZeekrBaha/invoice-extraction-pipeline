from evidence_extraction_pipeline.corrections import CorrectionLedger
from evidence_extraction_pipeline.ingestion import InMemoryIngestionRepository
from evidence_extraction_pipeline.provenance import Confidence, ExtractedField, FieldSource, ModelMetadata
from evidence_extraction_pipeline.retrieval import TrustedPatchRetriever


def extracted_total_field(value: float) -> ExtractedField:
    return ExtractedField(
        field_path="invoice.total",
        value_raw=f"${value:.2f}",
        value_normalized={"amount": value, "currency": "USD"},
        schema_type="invoice",
        schema_version="1.0.0",
        source=FieldSource(
            document_version_id="docv_123",
            parse_artifact_id="parse_456",
            page_number=1,
            block_id="p1-b2",
            char_start=18,
            char_end=30,
            quote=f"Total Due ${value:.2f}",
        ),
        model=ModelMetadata(
            extract_model="stub-invoice-extractor",
            verify_model=None,
            prompt_hash="sha256:stub123",
            few_shot_ids=[],
        ),
        confidence=Confidence(raw=0.9, calibrated=0.9, features={}),
        validation_failures=[],
        route_status="needs_review",
        needs_review_reason="manual test",
    )


def test_trusted_patch_retriever_returns_only_promoted_matching_field_corrections() -> None:
    ledger = CorrectionLedger()
    trusted = ledger.record_edit(
        tenant_id="tenant_a",
        extracted_field_id="field_1",
        extracted_field=extracted_total_field(99.0),
        corrected_value={"amount": 21.65, "currency": "USD"},
        reviewer_id="reviewer_1",
        reason_code="wrong_field",
    )
    ledger.promote(trusted.id, promotion_status="trusted_patch")
    ledger.record_edit(
        tenant_id="tenant_a",
        extracted_field_id="field_2",
        extracted_field=extracted_total_field(88.0),
        corrected_value={"amount": 20.0, "currency": "USD"},
        reviewer_id="reviewer_1",
        reason_code="wrong_field",
    )
    retriever = TrustedPatchRetriever(ledger)

    patches = retriever.for_field_path("invoice.total")

    assert len(patches) == 1
    assert patches[0].correction_event_id == trusted.id
    assert patches[0].field_path == "invoice.total"
    assert patches[0].corrected_value == {"amount": 21.65, "currency": "USD"}
    assert patches[0].original_value == {"amount": 99.0, "currency": "USD"}


def test_trusted_patch_retriever_ignores_other_field_paths() -> None:
    ledger = CorrectionLedger()
    event = ledger.record_edit(
        tenant_id="tenant_a",
        extracted_field_id="field_1",
        extracted_field=extracted_total_field(99.0),
        corrected_value={"amount": 21.65, "currency": "USD"},
        reviewer_id="reviewer_1",
        reason_code="wrong_field",
    )
    ledger.promote(event.id, promotion_status="trusted_patch")
    retriever = TrustedPatchRetriever(ledger)

    assert retriever.for_field_path("invoice.tax") == []


def test_trusted_patch_retriever_can_read_repository_persisted_corrections() -> None:
    ledger = CorrectionLedger()
    repository = InMemoryIngestionRepository()
    trusted = ledger.record_edit(
        tenant_id="tenant_a",
        extracted_field_id="field_1",
        extracted_field=extracted_total_field(99.0),
        corrected_value={"amount": 21.65, "currency": "USD"},
        reviewer_id="reviewer_1",
        reason_code="wrong_field",
    )
    trusted = ledger.promote(trusted.id, promotion_status="trusted_patch")
    repository.save_correction_event(trusted)
    untrusted = ledger.record_edit(
        tenant_id="tenant_a",
        extracted_field_id="field_2",
        extracted_field=extracted_total_field(88.0),
        corrected_value={"amount": 20.0, "currency": "USD"},
        reviewer_id="reviewer_1",
        reason_code="wrong_field",
    )
    repository.save_correction_event(untrusted)
    retriever = TrustedPatchRetriever(repository)

    patches = retriever.for_field_path("invoice.total")

    assert len(patches) == 1
    assert patches[0].correction_event_id == trusted.id
    assert patches[0].corrected_value == {"amount": 21.65, "currency": "USD"}
