import os
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from evidence_extraction_pipeline import __version__
from evidence_extraction_pipeline.auth import (
    ApiKeyStore,
    AuthenticatedTenant,
    assert_tenant_owns_resource,
    make_tenant_dependency,
)
from evidence_extraction_pipeline.ingestion import (
    IngestionRejected,
    InMemoryIngestionRepository,
    IngestionService,
)
from evidence_extraction_pipeline.corrections import PromotionStatus
from evidence_extraction_pipeline.pipeline import PipelineService
from evidence_extraction_pipeline.security import redact_pii_in_value
from evidence_extraction_pipeline.tracing import instrument_pipeline

_STATIC_DIR = Path(__file__).parent / "static"


class TextPipelineRequest(BaseModel):
    tenant_id: str = Field(min_length=1)
    uploaded_by: str = Field(min_length=1)
    filename: str = Field(min_length=1)
    text: str = Field(min_length=1, pattern=r"\S")


class ReviewEditRequest(BaseModel):
    tenant_id: str = Field(min_length=1)
    reviewer_id: str = Field(min_length=1)
    corrected_value: dict
    reason_code: str = Field(min_length=1)


class CorrectionPromotionRequest(BaseModel):
    promotion_status: PromotionStatus


class BulkDeactivateRequest(BaseModel):
    event_ids: list[str] = Field(min_length=1)


class ReviewClaimRequest(BaseModel):
    reviewer_id: str = Field(min_length=1)
    lock_duration_seconds: int = Field(default=300, gt=0)


def create_app(
    ingestion_repository: InMemoryIngestionRepository | None = None,
    pipeline_service: PipelineService | None = None,
    api_key_store: ApiKeyStore | None = None,
    enable_tracing: bool = True,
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

    if enable_tracing:
        instrument_pipeline(pipeline)

    store = api_key_store or ApiKeyStore.from_environment()
    auth_enabled = bool(store.key_to_tenant)
    tenant_dep = make_tenant_dependency(store) if auth_enabled else None

    def _optional_auth() -> AuthenticatedTenant | None:
        return None

    auth: Depends = Depends(tenant_dep) if auth_enabled else Depends(_optional_auth)

    def _tenant_id(request_tenant_id: str, authenticated: AuthenticatedTenant | None) -> str:
        return authenticated.tenant_id if authenticated is not None else request_tenant_id

    def _set_tenant_context(tenant_id: str) -> None:
        set_tenant_context = getattr(repository, "set_tenant_context", None)
        if callable(set_tenant_context):
            set_tenant_context(tenant_id)

    def _review_queue_item_by_id(item_id: str):
        return next(
            (item for item in repository.list_review_queue_items() if item.id == item_id),
            None,
        )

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
        _auth: AuthenticatedTenant | None = auth,
    ) -> dict[str, str | bool]:
        raw_bytes = await file.read()
        tenant_id = _tenant_id(tenant_id, _auth)
        _set_tenant_context(tenant_id)
        try:
            result = ingestion_service.ingest_upload(
                tenant_id=tenant_id,
                uploaded_by=uploaded_by,
                filename=file.filename or "upload.bin",
                content_type=file.content_type or "application/octet-stream",
                raw_bytes=raw_bytes,
            )
        except IngestionRejected as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "document_version_id": result.document_version_id,
            "file_sha256": result.file_sha256,
            "created": result.created,
        }

    @app.post("/pipeline/text", status_code=status.HTTP_202_ACCEPTED)
    def pipeline_text(request: TextPipelineRequest, _auth: AuthenticatedTenant | None = auth) -> dict[str, str | int | None]:
        tenant_id = _tenant_id(request.tenant_id, _auth)
        _set_tenant_context(tenant_id)
        try:
            result = pipeline.process_text_upload(
                tenant_id=tenant_id,
                uploaded_by=request.uploaded_by,
                filename=request.filename,
                text=request.text,
            )
        except IngestionRejected as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "status": result.status,
            "document_version_id": result.document_version_id,
            "extraction_run_id": result.extraction_run_id,
            "extracted_field_count": result.extracted_field_count,
            "review_queue_item_id": result.review_queue_item_id,
        }

    @app.post("/pipeline/pdf", status_code=status.HTTP_202_ACCEPTED)
    async def pipeline_pdf(
        tenant_id: str = Form(...),
        uploaded_by: str = Form(...),
        file: UploadFile = File(...),
        _auth: AuthenticatedTenant | None = auth,
    ) -> dict[str, str | int | None]:
        raw_bytes = await file.read()
        tenant_id = _tenant_id(tenant_id, _auth)
        _set_tenant_context(tenant_id)
        try:
            result = pipeline.process_pdf_upload(
                tenant_id=tenant_id,
                uploaded_by=uploaded_by,
                filename=file.filename or "upload.pdf",
                pdf_bytes=raw_bytes,
            )
        except IngestionRejected as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "status": result.status,
            "document_version_id": result.document_version_id,
            "extraction_run_id": result.extraction_run_id,
            "extracted_field_count": result.extracted_field_count,
            "review_queue_item_id": result.review_queue_item_id,
        }

    @app.get("/pipeline/runs/{extraction_run_id}")
    def pipeline_run_status(extraction_run_id: str, _auth: AuthenticatedTenant | None = auth) -> dict:
        if _auth is not None:
            _set_tenant_context(_auth.tenant_id)
        result = pipeline.get_run_status(extraction_run_id)
        if result is None:
            raise HTTPException(status_code=404, detail="pipeline run not found")
        run_tenant_id = pipeline.get_run_tenant_id(extraction_run_id)
        if _auth is not None and run_tenant_id is not None:
            assert_tenant_owns_resource(_auth, run_tenant_id)
        fields = result.fields
        if fields and not isinstance(fields[0], dict):
            fields = [
                {
                    "field_path": f.field_path,
                    "value_normalized": redact_pii_in_value(f.value_normalized),
                    "route_status": f.route_status,
                    "needs_review_reason": f.needs_review_reason,
                    "correction_event_ids": f.correction_event_ids,
                }
                for f in fields
            ]
        else:
            fields = [
                {**f, "value_normalized": redact_pii_in_value(f.get("value_normalized"))}
                for f in fields
            ]
        return {
            "status": result.status,
            "extraction_run_id": result.extraction_run_id,
            "review_queue_item_id": result.review_queue_item_id,
            "fields": fields,
        }

    @app.post("/review/{extraction_run_id}/fields/{field_path:path}/edit")
    def review_edit(extraction_run_id: str, field_path: str, request: ReviewEditRequest, _auth: AuthenticatedTenant | None = auth) -> dict:
        tenant_id = _tenant_id(request.tenant_id, _auth)
        _set_tenant_context(tenant_id)
        if _auth is not None:
            run_tenant_id = pipeline.get_run_tenant_id(extraction_run_id)
            if run_tenant_id is None:
                raise HTTPException(status_code=404, detail="pipeline run not found")
            assert_tenant_owns_resource(_auth, run_tenant_id)
        try:
            event = pipeline.record_review_edit(
                tenant_id=tenant_id,
                extraction_run_id=extraction_run_id,
                field_path=field_path,
                corrected_value=request.corrected_value,
                reviewer_id=request.reviewer_id,
                reason_code=request.reason_code,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if event is None:
            raise HTTPException(status_code=404, detail="field not found")
        return {
            "correction_event_id": event.id,
            "field_path": event.field_path,
            "original_value": event.original_value,
            "corrected_value": event.corrected_value,
            "promotion_status": event.promotion_status,
        }

    @app.get("/review/queue")
    def review_queue_list(_auth: AuthenticatedTenant | None = auth) -> list[dict]:
        if _auth is not None:
            _set_tenant_context(_auth.tenant_id)
        items = repository.list_review_queue_items(
            tenant_id=_auth.tenant_id if _auth is not None else None
        )
        return [
            {
                "id": item.id,
                "tenant_id": item.tenant_id,
                "extraction_run_id": item.extraction_run_id,
                "status": item.status,
                "field_paths": item.field_paths,
                "priority": item.priority,
                "needs_review_reasons": item.needs_review_reasons,
                "created_at": item.created_at.isoformat(),
                "locked_by": item.locked_by,
            }
            for item in items
        ]

    @app.post("/review/queue/{item_id}/claim")
    def review_queue_claim(item_id: str, request: ReviewClaimRequest, _auth: AuthenticatedTenant | None = auth) -> dict:
        if _auth is not None:
            _set_tenant_context(_auth.tenant_id)
            existing = _review_queue_item_by_id(item_id)
            if existing is None:
                raise HTTPException(status_code=404, detail="review queue item not found")
            assert_tenant_owns_resource(_auth, existing.tenant_id)
        item = repository.claim_review_queue_item(
            item_id=item_id,
            reviewer_id=request.reviewer_id,
            lock_duration_seconds=request.lock_duration_seconds,
        )
        if item is None:
            raise HTTPException(status_code=409, detail="item not available for claiming")
        return {
            "id": item.id,
            "extraction_run_id": item.extraction_run_id,
            "status": item.status,
            "locked_by": item.locked_by,
        }

    @app.post("/review/queue/{item_id}/release")
    def review_queue_release(item_id: str, request: ReviewClaimRequest, _auth: AuthenticatedTenant | None = auth) -> dict:
        if _auth is not None:
            _set_tenant_context(_auth.tenant_id)
            existing = _review_queue_item_by_id(item_id)
            if existing is None:
                raise HTTPException(status_code=404, detail="review queue item not found")
            assert_tenant_owns_resource(_auth, existing.tenant_id)
        item = repository.release_review_queue_item(
            item_id=item_id,
            reviewer_id=request.reviewer_id,
        )
        if item is None:
            raise HTTPException(status_code=404, detail="item not found or not locked by you")
        return {
            "id": item.id,
            "extraction_run_id": item.extraction_run_id,
            "status": item.status,
        }

    @app.post("/corrections/{correction_event_id}/promote")
    def promote_correction(correction_event_id: str, request: CorrectionPromotionRequest, _auth: AuthenticatedTenant | None = auth) -> dict:
        if _auth is not None:
            _set_tenant_context(_auth.tenant_id)
            correction_tenant_id = pipeline.get_correction_tenant_id(correction_event_id)
            if correction_tenant_id is None:
                raise HTTPException(status_code=404, detail="correction event not found")
            assert_tenant_owns_resource(_auth, correction_tenant_id)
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
    def delete_document(document_version_id: str, _auth: AuthenticatedTenant | None = auth) -> None:
        if _auth is not None:
            _set_tenant_context(_auth.tenant_id)
            document_version = repository.get_document_version_by_id(document_version_id)
            if document_version is None:
                raise HTTPException(status_code=404, detail="document not found")
            assert_tenant_owns_resource(_auth, document_version.tenant_id)
        found = pipeline.delete_document(document_version_id)
        if not found:
            raise HTTPException(status_code=404, detail="document not found")

    @app.post("/corrections/bulk-deactivate")
    def bulk_deactivate_corrections(request: BulkDeactivateRequest, _auth: AuthenticatedTenant | None = auth) -> dict:
        if _auth is not None:
            _set_tenant_context(_auth.tenant_id)
        missing_ids: list[str] = []
        correction_tenant_ids: dict[str, str] = {}
        for event_id in request.event_ids:
            correction_tenant_id = pipeline.get_correction_tenant_id(event_id)
            if correction_tenant_id is None:
                missing_ids.append(event_id)
            else:
                correction_tenant_ids[event_id] = correction_tenant_id
        if missing_ids:
            raise HTTPException(
                status_code=404,
                detail=f"correction events not found: {', '.join(missing_ids)}",
            )
        if _auth is not None:
            for event_id in request.event_ids:
                assert_tenant_owns_resource(_auth, correction_tenant_ids[event_id])
        retracted = pipeline.bulk_deactivate_corrections(request.event_ids)
        if not retracted:
            raise HTTPException(status_code=404, detail="correction events not found")
        return {"retracted_count": len(retracted)}

    @app.get("/metrics/operations")
    def metrics_operations(_auth: AuthenticatedTenant | None = auth) -> dict:
        if _auth is not None:
            _set_tenant_context(_auth.tenant_id)
        return pipeline.operations_metrics(
            tenant_id=_auth.tenant_id if _auth is not None else None
        )

    @app.get("/metrics/costs")
    def metrics_costs(_auth: AuthenticatedTenant | None = auth) -> dict:
        if _auth is not None:
            _set_tenant_context(_auth.tenant_id)
        records = pipeline.cost_ledger.records
        if _auth is not None:
            records = [
                record
                for record in records
                if record.tenant_id == _auth.tenant_id
            ]
        return {
            **pipeline.cost_ledger.summary_for(records),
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
                for record in records
            ],
        }

    return app
