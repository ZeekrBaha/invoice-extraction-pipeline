from evidence_extraction_pipeline.extraction.stub_invoice_extractor import StubInvoiceExtractor
from evidence_extraction_pipeline.ingestion import InMemoryIngestionRepository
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
        parse_artifact = self.repository.get_parse_artifact(document_version_id)
        fields = self.extractor.extract(
            document_version_id=document_version_id,
            parse_artifact=parse_artifact,
        )
        self.repository.save_extracted_fields(extraction_run_id, fields)
        self.review_queue.enqueue_if_needed(
            tenant_id=tenant_id,
            extraction_run_id=extraction_run_id,
            fields=fields,
        )
        return len(fields)
