from dataclasses import dataclass
import os
from time import perf_counter
from typing import Any, Protocol
from uuid import NAMESPACE_URL, uuid5

from evidence_extraction_pipeline.corrections import CorrectionEvent, CorrectionLedger
from evidence_extraction_pipeline.extraction.openai_invoice_extractor import OpenAIInvoiceExtractor
from evidence_extraction_pipeline.extraction.stub_invoice_extractor import StubInvoiceExtractor
from evidence_extraction_pipeline.ingestion import InMemoryIngestionRepository, IngestionService
from evidence_extraction_pipeline.metrics import CostLedger, ExtractionCostRecord
from evidence_extraction_pipeline.parsing import TextParser
from evidence_extraction_pipeline.review_queue import ReviewQueueService
from evidence_extraction_pipeline.retrieval import TrustedPatchRetriever
from evidence_extraction_pipeline.workers.extraction_worker import ExtractionWorker
from evidence_extraction_pipeline.workers.parse_worker import ParseWorker


class InvoiceExtractor(Protocol):
    extract_model: str

    def extract(self, *, document_version_id: str, parse_artifact: Any) -> list[Any]:
        ...


@dataclass(frozen=True)
class PipelineResult:
    status: str
    document_version_id: str
    extraction_run_id: str
    extracted_field_count: int
    review_queue_item_id: str | None


@dataclass(frozen=True)
class PipelineRunStatus:
    status: str
    extraction_run_id: str
    review_queue_item_id: str | None
    fields: list[dict]


class PipelineService:
    @classmethod
    def from_environment(cls) -> "PipelineService":
        provider = os.environ.get("EXTRACTION_PROVIDER", "stub").strip().lower()
        if provider == "openai":
            return cls(extractor=OpenAIInvoiceExtractor.from_environment())
        return cls()

    def __init__(
        self,
        *,
        repository: InMemoryIngestionRepository | None = None,
        review_queue: ReviewQueueService | None = None,
        correction_ledger: CorrectionLedger | None = None,
        cost_ledger: CostLedger | None = None,
        extractor: InvoiceExtractor | None = None,
    ):
        self.repository = repository or InMemoryIngestionRepository()
        self.review_queue = review_queue or ReviewQueueService()
        self.correction_ledger = correction_ledger or CorrectionLedger()
        self.cost_ledger = cost_ledger or CostLedger()
        self.ingestion = IngestionService(self.repository)
        self.parser = TextParser(parser_version="0.1.0")
        self.extractor = extractor or StubInvoiceExtractor(
            extract_model="openai-compatible-stub-invoice-extractor",
            prompt_hash="sha256:stub123",
            trusted_patch_retriever=TrustedPatchRetriever(self.correction_ledger),
        )
        self._run_statuses: list[str] = []

    def process_text_upload(
        self,
        *,
        tenant_id: str,
        uploaded_by: str,
        filename: str,
        text: str,
    ) -> PipelineResult:
        ingest_result = self.ingestion.ingest_upload(
            tenant_id=tenant_id,
            uploaded_by=uploaded_by,
            filename=filename,
            content_type="text/plain",
            raw_bytes=text.encode("utf-8"),
        )
        ParseWorker(
            repository=self.repository,
            parser=self.parser,
            worker_id="pipeline_parse_worker",
        ).run_once(limit=1)
        extraction_run_id = str(
            uuid5(NAMESPACE_URL, f"{tenant_id}:{ingest_result.document_version_id}:invoice:1.0.0")
        )
        extraction_started = perf_counter()
        extracted_count = ExtractionWorker(
            repository=self.repository,
            extractor=self.extractor,
            review_queue=self.review_queue,
        ).extract_document(
            tenant_id=tenant_id,
            extraction_run_id=extraction_run_id,
            document_version_id=ingest_result.document_version_id,
        )
        latency_ms = int((perf_counter() - extraction_started) * 1000)
        self.cost_ledger.record(
            ExtractionCostRecord(
                extraction_run_id=extraction_run_id,
                model=self.extractor.extract_model,
                tokens_input=max(1, len(text.split())),
                tokens_output=max(1, extracted_count * 12),
                cost_usd=0.0,
                latency_ms=latency_ms,
            )
        )
        review_item = self._review_item_for_run(extraction_run_id)
        status = "queued_for_review" if review_item is not None else "accepted"

        self._run_statuses.append(status)
        return PipelineResult(
            status=status,
            document_version_id=ingest_result.document_version_id,
            extraction_run_id=extraction_run_id,
            extracted_field_count=extracted_count,
            review_queue_item_id=review_item.id if review_item else None,
        )

    def operations_metrics(self) -> dict:
        total = len(self._run_statuses)
        accepted = self._run_statuses.count("accepted")
        review = self._run_statuses.count("queued_for_review")
        return {
            "total_runs": total,
            "automation_rate": round(accepted / total, 4) if total else 0.0,
            "review_rate": round(review / total, 4) if total else 0.0,
        }

    def _review_item_for_run(self, extraction_run_id: str):
        return next(
            (
                item
                for item in self.review_queue.items
                if item.extraction_run_id == extraction_run_id
            ),
            None,
        )

    def get_run_status(self, extraction_run_id: str) -> PipelineRunStatus | None:
        fields = self.repository.get_extracted_fields(extraction_run_id)
        if not fields:
            return None

        review_item = self._review_item_for_run(extraction_run_id)
        return PipelineRunStatus(
            status="queued_for_review" if review_item else "accepted",
            extraction_run_id=extraction_run_id,
            review_queue_item_id=review_item.id if review_item else None,
            fields=[
                {
                    "field_path": field.field_path,
                    "value_normalized": field.value_normalized,
                    "route_status": field.route_status,
                    "needs_review_reason": field.needs_review_reason,
                    "correction_event_ids": field.correction_event_ids,
                }
                for field in fields
            ],
        )

    def record_review_edit(
        self,
        *,
        tenant_id: str,
        extraction_run_id: str,
        field_path: str,
        corrected_value: Any,
        reviewer_id: str,
        reason_code: str,
    ) -> CorrectionEvent | None:
        fields = self.repository.get_extracted_fields(extraction_run_id)
        for index, field in enumerate(fields):
            if field.field_path == field_path:
                return self.correction_ledger.record_edit(
                    tenant_id=tenant_id,
                    extracted_field_id=f"{extraction_run_id}:{index}:{field.field_path}",
                    extracted_field=field,
                    corrected_value=corrected_value,
                    reviewer_id=reviewer_id,
                    reason_code=reason_code,
                )
        return None

    def promote_correction(self, correction_event_id: str, *, promotion_status: str) -> CorrectionEvent | None:
        try:
            return self.correction_ledger.promote(
                correction_event_id,
                promotion_status=promotion_status,
            )
        except KeyError:
            return None
