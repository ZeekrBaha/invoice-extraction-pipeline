from evidence_extraction_pipeline.corrections import CorrectionLedger
from evidence_extraction_pipeline.extraction.stub_invoice_extractor import StubInvoiceExtractor
from evidence_extraction_pipeline.parsing import TextParser
from evidence_extraction_pipeline.provenance import Confidence, ExtractedField, FieldSource, ModelMetadata
from evidence_extraction_pipeline.retrieval import TrustedPatchRetriever


def historical_total_field(value: float) -> ExtractedField:
    return ExtractedField(
        field_path="invoice.total",
        value_raw=f"${value:.2f}",
        value_normalized={"amount": value, "currency": "USD"},
        schema_type="invoice",
        schema_version="1.0.0",
        source=FieldSource(
            document_version_id="docv_old",
            parse_artifact_id="parse_old",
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


def test_stub_extractor_records_trusted_patch_ids_as_few_shots() -> None:
    ledger = CorrectionLedger()
    trusted = ledger.record_edit(
        tenant_id="tenant_a",
        extracted_field_id="field_1",
        extracted_field=historical_total_field(99.0),
        corrected_value={"amount": 21.65, "currency": "USD"},
        reviewer_id="reviewer_1",
        reason_code="wrong_field",
    )
    ledger.promote(trusted.id, promotion_status="trusted_patch")
    ledger.record_edit(
        tenant_id="tenant_a",
        extracted_field_id="field_2",
        extracted_field=historical_total_field(88.0),
        corrected_value={"amount": 20.0, "currency": "USD"},
        reviewer_id="reviewer_1",
        reason_code="wrong_field",
    )
    artifact = TextParser(parser_version="0.1.0").parse(
        document_version_id="docv_new",
        text="Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
    )
    extractor = StubInvoiceExtractor(
        extract_model="stub-invoice-extractor",
        prompt_hash="sha256:stub123",
        trusted_patch_retriever=TrustedPatchRetriever(ledger),
    )

    fields = extractor.extract(document_version_id="docv_new", parse_artifact=artifact)

    assert fields[0].model.few_shot_ids == [trusted.id]
    assert fields[0].confidence.features["trusted_patch_count"] == 1
