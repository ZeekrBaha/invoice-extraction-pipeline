from evidence_extraction_pipeline.extraction.stub_invoice_extractor import StubInvoiceExtractor
from evidence_extraction_pipeline.ingestion import ExtractionRunRecord, InMemoryIngestionRepository
from evidence_extraction_pipeline.review_queue import ReviewQueueService


class ExtractionWorker:
    def __init__(
        self,
        *,
        repository: InMemoryIngestionRepository,
        extractor: StubInvoiceExtractor,
        review_queue: ReviewQueueService,
    ):
        self.repository = repository
        self.extractor = extractor
        self.review_queue = review_queue

    def extract_document(
        self,
        *,
        tenant_id: str,
        extraction_run_id: str,
        document_version_id: str,
    ) -> int:
        _set_repository_tenant_context(self.repository, tenant_id)
        parse_artifact = self.repository.get_parse_artifact(document_version_id)
        fields = self.extractor.extract(
            document_version_id=document_version_id,
            parse_artifact=parse_artifact,
        )
        first_field = fields[0] if fields else None
        self.repository.save_extraction_run(
            ExtractionRunRecord(
                id=extraction_run_id,
                tenant_id=tenant_id,
                document_version_id=document_version_id,
                schema_type=first_field.schema_type if first_field else "invoice",
                schema_version=first_field.schema_version if first_field else "1.0.0",
                prompt_hash=(
                    first_field.model.prompt_hash
                    if first_field
                    else getattr(self.extractor, "prompt_hash", None)
                ),
                extract_model=(
                    first_field.model.extract_model
                    if first_field
                    else self.extractor.extract_model
                ),
                verify_model=first_field.model.verify_model if first_field else None,
                status="completed",
            )
        )
        self.repository.save_extracted_fields(extraction_run_id, fields)
        review_item = self.review_queue.enqueue_if_needed(
            tenant_id=tenant_id,
            extraction_run_id=extraction_run_id,
            fields=fields,
        )
        if review_item is not None:
            self.repository.save_review_queue_item(review_item)
        return len(fields)


def _set_repository_tenant_context(repository: object, tenant_id: str) -> None:
    set_tenant_context = getattr(repository, "set_tenant_context", None)
    if callable(set_tenant_context):
        set_tenant_context(tenant_id)
