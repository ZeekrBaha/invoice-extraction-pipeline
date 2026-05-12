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
from evidence_extraction_pipeline.parsing import PdfParser, TextParser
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
        repository = None
        database_url = os.environ.get("DATABASE_URL")
        if database_url:
            import psycopg

            from evidence_extraction_pipeline.db.postgres_repository import (
                PostgresIngestionRepository,
            )
            from evidence_extraction_pipeline.storage import get_storage_client

            repository = PostgresIngestionRepository(
                lambda: psycopg.connect(database_url),
                storage_client=get_storage_client(),
            )

        provider = os.environ.get("EXTRACTION_PROVIDER", "stub").strip().lower()
        if provider == "openai":
            return cls(
                repository=repository,
                extractor=OpenAIInvoiceExtractor.from_environment(),
            )
        return cls(repository=repository)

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
        self.text_parser = TextParser(parser_version="0.1.0")
        self.pdf_parser = PdfParser(parser_version="0.1.0")
        self.extractor = extractor or StubInvoiceExtractor(
            extract_model="openai-compatible-stub-invoice-extractor",
            prompt_hash="sha256:stub123",
            trusted_patch_retriever=TrustedPatchRetriever(self.repository),
        )
        self._run_statuses: list[str] = []
        self._run_outcomes: list[tuple[str, str]] = []

    def process_text_upload(
        self,
        *,
        tenant_id: str,
        uploaded_by: str,
        filename: str,
        text: str,
    ) -> PipelineResult:
        _set_repository_tenant_context(self.repository, tenant_id)
        ingest_result = self.ingestion.ingest_upload(
            tenant_id=tenant_id,
            uploaded_by=uploaded_by,
            filename=filename,
            content_type="text/plain",
            raw_bytes=text.encode("utf-8"),
        )
        ParseWorker(
            repository=self.repository,
            parser=self.text_parser,
            worker_id="pipeline_parse_worker",
        ).run_once(limit=max(1, self.repository.outbox_event_count()))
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
        cost_record = ExtractionCostRecord(
            extraction_run_id=extraction_run_id,
            model=self.extractor.extract_model,
            tokens_input=max(1, len(text.split())),
            tokens_output=max(1, extracted_count * 12),
            cost_usd=0.0,
            latency_ms=latency_ms,
            tenant_id=tenant_id,
        )
        self.cost_ledger.record(cost_record)
        self.repository.update_extraction_run_metrics(
            extraction_run_id,
            tokens=_tokens_from_cost_record(cost_record),
            cost_usd=cost_record.cost_usd,
            latency_ms=cost_record.latency_ms,
        )
        review_item = self._review_item_for_run(extraction_run_id)
        status = "queued_for_review" if review_item is not None else "accepted"

        self._run_statuses.append(status)
        self._run_outcomes.append((tenant_id, status))
        return PipelineResult(
            status=status,
            document_version_id=ingest_result.document_version_id,
            extraction_run_id=extraction_run_id,
            extracted_field_count=extracted_count,
            review_queue_item_id=review_item.id if review_item else None,
        )

    def process_pdf_upload(
        self,
        *,
        tenant_id: str,
        uploaded_by: str,
        filename: str,
        pdf_bytes: bytes,
    ) -> PipelineResult:
        _set_repository_tenant_context(self.repository, tenant_id)
        ingest_result = self.ingestion.ingest_upload(
            tenant_id=tenant_id,
            uploaded_by=uploaded_by,
            filename=filename,
            content_type="application/pdf",
            raw_bytes=pdf_bytes,
        )
        ParseWorker(
            repository=self.repository,
            parser=self.text_parser,
            pdf_parser=self.pdf_parser,
            worker_id="pipeline_pdf_parse_worker",
        ).run_once(limit=max(1, self.repository.outbox_event_count()))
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
        cost_record = ExtractionCostRecord(
            extraction_run_id=extraction_run_id,
            model=self.extractor.extract_model,
            tokens_input=max(1, len(pdf_bytes) // 4),
            tokens_output=max(1, extracted_count * 12),
            cost_usd=0.0,
            latency_ms=latency_ms,
            tenant_id=tenant_id,
        )
        self.cost_ledger.record(cost_record)
        self.repository.update_extraction_run_metrics(
            extraction_run_id,
            tokens=_tokens_from_cost_record(cost_record),
            cost_usd=cost_record.cost_usd,
            latency_ms=cost_record.latency_ms,
        )
        review_item = self._review_item_for_run(extraction_run_id)
        status = "queued_for_review" if review_item is not None else "accepted"
        self._run_statuses.append(status)
        self._run_outcomes.append((tenant_id, status))
        return PipelineResult(
            status=status,
            document_version_id=ingest_result.document_version_id,
            extraction_run_id=extraction_run_id,
            extracted_field_count=extracted_count,
            review_queue_item_id=review_item.id if review_item else None,
        )

    def operations_metrics(self, *, tenant_id: str | None = None) -> dict:
        statuses = self._run_statuses
        if tenant_id is not None:
            statuses = [
                status
                for outcome_tenant_id, status in self._run_outcomes
                if outcome_tenant_id == tenant_id
            ]
        total = len(statuses)
        accepted = statuses.count("accepted")
        review = statuses.count("queued_for_review")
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
                    "value_raw": field.value_raw,
                    "source": field.source.model_dump() if field.source else None,
                    "model": field.model.model_dump(),
                    "confidence": field.confidence.model_dump(),
                    "validation_failures": field.validation_failures,
                    "route_status": field.route_status,
                    "needs_review_reason": field.needs_review_reason,
                    "correction_event_ids": field.correction_event_ids,
                }
                for field in fields
            ],
        )

    def get_run_tenant_id(self, extraction_run_id: str) -> str | None:
        fields = self.repository.get_extracted_fields(extraction_run_id)
        for field in fields:
            if field.source is None:
                continue
            document_version = self.repository.get_document_version_by_id(
                field.source.document_version_id
            )
            if document_version is not None:
                return document_version.tenant_id
        review_item = self._review_item_for_run(extraction_run_id)
        return review_item.tenant_id if review_item else None

    def get_correction_tenant_id(self, correction_event_id: str) -> str | None:
        persisted = self.repository.get_correction_event(correction_event_id)
        if persisted is not None:
            return persisted.tenant_id
        for event in self.correction_ledger.events:
            if event.id == correction_event_id:
                return event.tenant_id
        return None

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
                event = self.correction_ledger.record_edit(
                    tenant_id=tenant_id,
                    extracted_field_id=f"{extraction_run_id}:{index}:{field.field_path}",
                    extracted_field=field,
                    corrected_value=corrected_value,
                    reviewer_id=reviewer_id,
                    reason_code=reason_code,
                )
                self.repository.save_correction_event(event)
                self.repository.add_correction_event_id_to_field(
                    extraction_run_id=extraction_run_id,
                    field_path=field_path,
                    correction_event_id=event.id,
                )
                return event
        return None

    def promote_correction(self, correction_event_id: str, *, promotion_status: str) -> CorrectionEvent | None:
        try:
            event = self.correction_ledger.promote(
                correction_event_id,
                promotion_status=promotion_status,
            )
            self.repository.update_correction_promotion_status(
                correction_event_id,
                promotion_status=promotion_status,
            )
            return event
        except KeyError:
            return self.repository.update_correction_promotion_status(
                correction_event_id,
                promotion_status=promotion_status,
            )

    def bulk_deactivate_corrections(self, event_ids: list[str]) -> list[CorrectionEvent]:
        retracted = self.correction_ledger.bulk_deactivate(event_ids)
        persisted = self.repository.bulk_update_correction_promotion_status(
            event_ids,
            promotion_status="retracted",
        )
        if retracted:
            return retracted
        return persisted

    def delete_document(self, document_version_id: str) -> bool:
        run_ids = self.repository.get_run_ids_for_document(document_version_id)
        found = self.repository.delete_document(document_version_id)
        if not found:
            return False
        self.correction_ledger.events = [
            event
            for event in self.correction_ledger.events
            if not any(event.extracted_field_id.startswith(f"{run_id}:") for run_id in run_ids)
        ]
        return True


def _tokens_from_cost_record(record: ExtractionCostRecord) -> dict[str, int]:
    return {
        "input": record.tokens_input,
        "output": record.tokens_output,
        "cached_input": record.tokens_cached_input,
        "retry_count": record.retry_count,
    }


def _set_repository_tenant_context(repository: object, tenant_id: str) -> None:
    set_tenant_context = getattr(repository, "set_tenant_context", None)
    if callable(set_tenant_context):
        set_tenant_context(tenant_id)
