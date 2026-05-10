import os
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from evidence_extraction_pipeline import __version__
from evidence_extraction_pipeline.ingestion import InMemoryIngestionRepository, IngestionService
from evidence_extraction_pipeline.pipeline import PipelineService

_STATIC_DIR = Path(__file__).parent / "static"


class TextPipelineRequest(BaseModel):
    tenant_id: str = Field(min_length=1)
    uploaded_by: str = Field(min_length=1)
    filename: str = Field(min_length=1)
    text: str = Field(min_length=1)


class ReviewEditRequest(BaseModel):
    tenant_id: str = Field(min_length=1)
    reviewer_id: str = Field(min_length=1)
    corrected_value: dict
    reason_code: str = Field(min_length=1)


class CorrectionPromotionRequest(BaseModel):
    promotion_status: str = Field(pattern=r"^(quarantined|trusted_patch|training_candidate|retracted)$")


class BulkDeactivateRequest(BaseModel):
    event_ids: list[str] = Field(min_length=1)


def create_app(
    ingestion_repository: InMemoryIngestionRepository | None = None,
    pipeline_service: PipelineService | None = None,
) -> FastAPI:
    pipeline = pipeline_service or PipelineService.from_environment()
    repository = ingestion_repository or pipeline.repository
    ingestion_service = IngestionService(repository)
    app = FastAPI(
        title="Evidence Extraction Pipeline",
        version=__version__,
    )
    app.state.ingestion_repository = repository
    app.state.pipeline_service = pipeline

    if _STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

    @app.get("/review", include_in_schema=False)
    def review_ui() -> FileResponse:
        return FileResponse(str(_STATIC_DIR / "review.html"))

    @app.get("/health")
    def health() -> dict[str, str]:
        return {
            "service": "evidence-extraction-pipeline",
            "status": "ok",
            "version": __version__,
        }

    @app.post("/ingest", status_code=status.HTTP_202_ACCEPTED)
    async def ingest(
        tenant_id: str = Form(...),
        uploaded_by: str = Form(...),
        file: UploadFile = File(...),
    ) -> dict[str, str | bool]:
        raw_bytes = await file.read()
        result = ingestion_service.ingest_upload(
            tenant_id=tenant_id,
            uploaded_by=uploaded_by,
            filename=file.filename or "upload.bin",
            content_type=file.content_type or "application/octet-stream",
            raw_bytes=raw_bytes,
        )
        return {
            "document_version_id": result.document_version_id,
            "file_sha256": result.file_sha256,
            "created": result.created,
        }

    @app.post("/pipeline/text", status_code=status.HTTP_202_ACCEPTED)
    def pipeline_text(request: TextPipelineRequest) -> dict[str, str | int | None]:
        result = pipeline.process_text_upload(
            tenant_id=request.tenant_id,
            uploaded_by=request.uploaded_by,
            filename=request.filename,
            text=request.text,
        )
        return {
            "status": result.status,
            "document_version_id": result.document_version_id,
            "extraction_run_id": result.extraction_run_id,
            "extracted_field_count": result.extracted_field_count,
            "review_queue_item_id": result.review_queue_item_id,
        }

    @app.get("/pipeline/runs/{extraction_run_id}")
    def pipeline_run_status(extraction_run_id: str) -> dict:
        result = pipeline.get_run_status(extraction_run_id)
        if result is None:
            raise HTTPException(status_code=404, detail="pipeline run not found")
        return {
            "status": result.status,
            "extraction_run_id": result.extraction_run_id,
            "review_queue_item_id": result.review_queue_item_id,
            "fields": result.fields,
        }

    @app.post("/review/{extraction_run_id}/fields/{field_path:path}/edit")
    def review_edit(extraction_run_id: str, field_path: str, request: ReviewEditRequest) -> dict:
        event = pipeline.record_review_edit(
            tenant_id=request.tenant_id,
            extraction_run_id=extraction_run_id,
            field_path=field_path,
            corrected_value=request.corrected_value,
            reviewer_id=request.reviewer_id,
            reason_code=request.reason_code,
        )
        if event is None:
            raise HTTPException(status_code=404, detail="field not found")
        return {
            "correction_event_id": event.id,
            "field_path": event.field_path,
            "original_value": event.original_value,
            "corrected_value": event.corrected_value,
            "promotion_status": event.promotion_status,
        }

    @app.post("/corrections/{correction_event_id}/promote")
    def promote_correction(correction_event_id: str, request: CorrectionPromotionRequest) -> dict:
        event = pipeline.promote_correction(
            correction_event_id,
            promotion_status=request.promotion_status,
        )
        if event is None:
            raise HTTPException(status_code=404, detail="correction event not found")
        return {
            "correction_event_id": event.id,
            "promotion_status": event.promotion_status,
        }

    @app.delete("/documents/{document_version_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_document(document_version_id: str) -> None:
        found = repository.delete_document(document_version_id)
        if not found:
            raise HTTPException(status_code=404, detail="document not found")

    @app.post("/corrections/bulk-deactivate")
    def bulk_deactivate_corrections(request: BulkDeactivateRequest) -> dict:
        retracted = pipeline.correction_ledger.bulk_deactivate(request.event_ids)
        return {"retracted_count": len(retracted)}

    @app.get("/metrics/operations")
    def metrics_operations() -> dict:
        return pipeline.operations_metrics()

    @app.get("/metrics/costs")
    def metrics_costs() -> dict:
        return {
            **pipeline.cost_ledger.cost_summary(),
            "records": [
                {
                    "extraction_run_id": record.extraction_run_id,
                    "model": record.model,
                    "tokens_input": record.tokens_input,
                    "tokens_output": record.tokens_output,
                    "tokens_cached_input": record.tokens_cached_input,
                    "retry_count": record.retry_count,
                    "cache_hit_ratio": record.cache_hit_ratio,
                    "cost_usd": record.cost_usd,
                    "latency_ms": record.latency_ms,
                }
                for record in pipeline.cost_ledger.records
            ],
        }

    return app
