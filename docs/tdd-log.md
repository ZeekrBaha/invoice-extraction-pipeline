# TDD Log

Each implementation slice records the failing test first, the failure observed, the minimal implementation, and the passing command.

## Slice 1: Health endpoint

- Test first: `tests/test_health.py::test_health_endpoint_reports_service_status`
- Initial command: `.venv/bin/pytest tests/test_health.py`
- Initial failure: `ModuleNotFoundError: No module named 'evidence_extraction_pipeline'`
- Implementation summary: add minimal package and `create_app()` with `GET /health`
- Final passing command: `.venv/bin/pytest tests/test_health.py` -> `1 passed`

## Slice 2: Invoice schema contract

- Test first: `tests/test_invoice_schema.py`
- Initial command: `.venv/bin/pytest tests/test_invoice_schema.py`
- Initial failure: `ModuleNotFoundError: No module named 'evidence_extraction_pipeline.schemas'`
- Implementation summary: add `Invoice` and `InvoiceLineItem` Pydantic models with strict extra-field rejection, ISO currency pattern, non-negative money fields, line total validation, and invoice subtotal/tax/total validation.
- Final passing command: `.venv/bin/pytest tests/test_invoice_schema.py` -> `5 passed`

## Slice 3: Ingestion idempotency and outbox creation

- Test first: `tests/test_ingestion_service.py`
- Initial command: `.venv/bin/pytest tests/test_ingestion_service.py`
- Initial failure: `ModuleNotFoundError: No module named 'evidence_extraction_pipeline.ingestion'`
- Implementation summary: add tenant-scoped SHA-256 idempotency, deterministic document version ids, and parse_document outbox events in an in-memory repository.
- Final passing command: `.venv/bin/pytest tests/test_ingestion_service.py` -> `2 passed`

## Slice 4: Parser artifact contract

- Test first: `tests/test_parser_artifacts.py`
- Initial command: `.venv/bin/pytest tests/test_parser_artifacts.py`
- Initial failure: `ModuleNotFoundError: No module named 'evidence_extraction_pipeline.parsing'`
- Implementation summary: add deterministic `TextParser` that emits parser name/version, page count, OCR flag, stable block ids, and exclusive char offsets. Corrected one test expectation from `32` to the actual exclusive end offset.
- Final passing command: `.venv/bin/pytest tests/test_parser_artifacts.py` -> `1 passed`

## Slice 5: Provenance contract

- Test first: `tests/test_provenance_contract.py`
- Initial command: `.venv/bin/pytest tests/test_provenance_contract.py`
- Initial failure: `ModuleNotFoundError: No module named 'evidence_extraction_pipeline.provenance'`
- Implementation summary: add `FieldSource`, `ModelMetadata`, `Confidence`, and `ExtractedField` Pydantic models with source evidence, prompt hash validation, bounded confidence values, review-required computed state, provenance key, and auto-acceptance evidence enforcement.
- Final passing command: `.venv/bin/pytest tests/test_provenance_contract.py` -> `3 passed`

## Slice 6: Business validation and review routing

- Test first: `tests/test_review_routing.py`
- Initial command: `.venv/bin/pytest tests/test_review_routing.py`
- Initial failure: `ModuleNotFoundError: No module named 'evidence_extraction_pipeline.routing'`
- Implementation summary: add invoice total validation and `route_invoice_total()` that creates an `ExtractedField`, routing validation failures and low calibrated confidence to review while auto-accepting valid high-confidence fields.
- Final passing command: `.venv/bin/pytest tests/test_review_routing.py` -> `4 passed`

## Slice 7: Review queue item creation

- Test first: `tests/test_review_queue.py`
- Initial command: `.venv/bin/pytest tests/test_review_queue.py`
- Initial failure: `ModuleNotFoundError: No module named 'evidence_extraction_pipeline.review_queue'`
- Implementation summary: add `ReviewQueueService` and `ReviewQueueItem`; enqueue pending queue items only for fields requiring review, preserve field paths and reasons, and assign higher priority to validation failures than low confidence.
- Final passing command: `.venv/bin/pytest tests/test_review_queue.py` -> `3 passed`

## Slice 8: Correction ledger

- Test first: `tests/test_correction_ledger.py`
- Initial command: `.venv/bin/pytest tests/test_correction_ledger.py`
- Initial failure: `ModuleNotFoundError: No module named 'evidence_extraction_pipeline.corrections'`
- Implementation summary: add immutable `CorrectionEvent` records and `CorrectionLedger` for reviewer edits, changed-value enforcement, quarantined default promotion, trusted-patch promotion, and preservation of historical extracted field values.
- Final passing command: `.venv/bin/pytest tests/test_correction_ledger.py` -> `3 passed`

## Slice 9: Eval matchers

- Test first: `tests/test_eval_matchers.py`
- Initial command: `.venv/bin/pytest tests/test_eval_matchers.py`
- Initial failure: `ModuleNotFoundError: No module named 'evidence_extraction_pipeline.eval'`
- Implementation summary: add conservative eval matchers: exact string match, invoice-id match with whitespace trim only, money normalization for symbols/currency codes/commas, and normalized money comparison with tolerance.
- Final passing command: `.venv/bin/pytest tests/test_eval_matchers.py` -> `4 passed`

## Slice 10: Evaluation runner

- Test first: `tests/test_eval_runner.py`
- Initial command: `.venv/bin/pytest tests/test_eval_runner.py`
- Initial failure: `ModuleNotFoundError: No module named 'evidence_extraction_pipeline.eval.runner'`
- Implementation summary: add eval case/result dataclasses and `evaluate_case()` that compares predicted and gold fields by field path, dispatches to exact/invoice-id/money matchers, and returns per-field TP/FP/FN plus normalized-match flags.
- Final passing command: `.venv/bin/pytest tests/test_eval_runner.py` -> `4 passed`

## Slice 11: API ingestion endpoint

- Test first: `tests/test_ingest_api.py`
- Initial command: `.venv/bin/pytest tests/test_ingest_api.py`
- Initial failure: `TypeError: create_app() got an unexpected keyword argument 'ingestion_repository'`
- Implementation summary: add repository injection to `create_app()`, multipart `POST /ingest`, upload reading, `IngestionService` call, 202 response body, and `python-multipart` dependency for FastAPI form/file parsing.
- Final passing command: `.venv/bin/pytest tests/test_ingest_api.py` -> `2 passed`

## Slice 12: Worker outbox claiming

- Test first: `tests/test_outbox_claiming.py`
- Initial command: `.venv/bin/pytest tests/test_outbox_claiming.py`
- Initial failure: `AttributeError: 'InMemoryIngestionRepository' object has no attribute 'claim_pending_outbox_events'`
- Implementation summary: extend `OutboxEvent` with pending/processing/processed state, attempt count, lock owner/time, and processed timestamp; add in-memory claim and mark-processed repository methods that prevent double-claiming.
- Final passing command: `.venv/bin/pytest tests/test_outbox_claiming.py` -> `2 passed`

## Slice 13: Parse worker

- Test first: `tests/test_parse_worker.py`
- Initial command: `.venv/bin/pytest tests/test_parse_worker.py`
- Initial failure: `ModuleNotFoundError: No module named 'evidence_extraction_pipeline.workers'`
- Implementation summary: store uploaded bytes in the in-memory repository, add parse artifact persistence/accessors, and add `ParseWorker.run_once()` to claim parse events, decode text, run `TextParser`, save artifacts, and mark events processed.
- Final passing command: `.venv/bin/pytest tests/test_parse_worker.py` -> `2 passed`

## Slice 14: Deterministic extraction stub

- Test first: `tests/test_extraction_worker.py`
- Initial command: `.venv/bin/pytest tests/test_extraction_worker.py`
- Initial failure: `ModuleNotFoundError: No module named 'evidence_extraction_pipeline.extraction'`
- Implementation summary: add `StubInvoiceExtractor` that reads parse blocks, extracts subtotal/tax/total via deterministic regex, builds source evidence/model/confidence metadata, and returns a routed provenance-backed `ExtractedField` for `invoice.total`.
- Final passing command: `.venv/bin/pytest tests/test_extraction_worker.py` -> `2 passed`

## Slice 15: Extraction worker and review queue integration

- Test first: `tests/test_extraction_worker_integration.py`
- Initial command: `.venv/bin/pytest tests/test_extraction_worker_integration.py`
- Initial failure: `ModuleNotFoundError: No module named 'evidence_extraction_pipeline.workers.extraction_worker'`
- Implementation summary: add extracted-field persistence to the in-memory repository and `ExtractionWorker` that reads parse artifacts, runs the stub extractor, persists extracted fields by run id, and enqueues review items when routed fields require review.
- Final passing command: `.venv/bin/pytest tests/test_extraction_worker_integration.py` -> `2 passed`

## Slice 16: End-to-end pipeline service

- Test first: `tests/test_pipeline_service.py`
- Initial command: `.venv/bin/pytest tests/test_pipeline_service.py`
- Initial failure: `ModuleNotFoundError: No module named 'evidence_extraction_pipeline.pipeline'`
- Implementation summary: add `PipelineService` and `PipelineResult` to orchestrate text upload ingestion, parse worker, deterministic extraction worker, field persistence, review queue integration, and accepted/queued result status.
- Final passing command: `.venv/bin/pytest tests/test_pipeline_service.py` -> `2 passed`

## Slice 17: API pipeline text endpoint

- Test first: `tests/test_pipeline_api.py`
- Initial command: `.venv/bin/pytest tests/test_pipeline_api.py`
- Initial failure: `TypeError: create_app() got an unexpected keyword argument 'pipeline_service'`
- Implementation summary: add `TextPipelineRequest`, pipeline service injection, and `POST /pipeline/text` endpoint returning accepted/queued status, document version id, extraction run id, extracted field count, and review queue item id.
- Final passing command: `.venv/bin/pytest tests/test_pipeline_api.py` -> `2 passed`

## Slice 18: API pipeline run status endpoint

- Test first: `tests/test_pipeline_status_api.py`
- Initial command: `.venv/bin/pytest tests/test_pipeline_status_api.py`
- Initial failure: `404 Not Found` for `GET /pipeline/runs/{extraction_run_id}`
- Implementation summary: add `PipelineRunStatus`, `PipelineService.get_run_status()`, and `GET /pipeline/runs/{extraction_run_id}` returning accepted/review status, review queue item id, and persisted field summaries.
- Final passing command: `.venv/bin/pytest tests/test_pipeline_status_api.py` -> `2 passed`

## Slice 19: Review edit API

- Test first: `tests/test_review_edit_api.py`
- Initial command: `.venv/bin/pytest tests/test_review_edit_api.py`
- Initial failure: `404 Not Found` for review edit endpoint
- Implementation summary: add `ReviewEditRequest`, `PipelineService.record_review_edit()`, correction ledger ownership in the pipeline service, and review edit endpoint that records a correction event while preserving the historical extracted field.
- Final passing command: `.venv/bin/pytest tests/test_review_edit_api.py` -> `2 passed`

## Slice 20: Correction promotion API

- Test first: `tests/test_correction_promotion_api.py`
- Initial command: `.venv/bin/pytest tests/test_correction_promotion_api.py`
- Initial failure: `404 Not Found` for correction promotion endpoint
- Implementation summary: add correction promotion request validation, `PipelineService.promote_correction()`, and `POST /corrections/{id}/promote` endpoint that promotes correction events or returns 404 when missing.
- Final passing command: `.venv/bin/pytest tests/test_correction_promotion_api.py` -> `2 passed`

## Slice 21: Trusted patch retrieval

- Test first: `tests/test_trusted_patch_retrieval.py`
- Initial command: `.venv/bin/pytest tests/test_trusted_patch_retrieval.py`
- Initial failure: `ModuleNotFoundError: No module named 'evidence_extraction_pipeline.retrieval'`
- Implementation summary: add `TrustedPatch` and `TrustedPatchRetriever` that returns only `trusted_patch` correction events matching the requested field path, ignoring quarantined corrections and other fields.
- Final passing command: `.venv/bin/pytest tests/test_trusted_patch_retrieval.py` -> `2 passed`

## Slice 22: Patch-aware extraction stub

- Test first: `tests/test_patch_aware_extraction.py`
- Initial command: `.venv/bin/pytest tests/test_patch_aware_extraction.py`
- Initial failure: `TypeError: StubInvoiceExtractor.__init__() got an unexpected keyword argument 'trusted_patch_retriever'`
- Implementation summary: allow `StubInvoiceExtractor` to accept an optional trusted patch retriever, retrieve trusted patches for `invoice.total`, record patch correction ids in `model.few_shot_ids`, and expose trusted patch count in confidence features.
- Final passing command: `.venv/bin/pytest tests/test_patch_aware_extraction.py` -> `1 passed`

## Slice 23: Pipeline trusted patch loop

- Test first: `tests/test_pipeline_trusted_patch_loop.py`
- Initial command: `.venv/bin/pytest tests/test_pipeline_trusted_patch_loop.py`
- Initial failure: future extraction had empty `model.few_shot_ids` after correction promotion.
- Implementation summary: wire `PipelineService` extractor with `TrustedPatchRetriever(self.correction_ledger)` so promoted corrections are visible to future extraction runs.
- Final passing command: `.venv/bin/pytest tests/test_pipeline_trusted_patch_loop.py` -> `1 passed`

## Slice 24: Prompt injection guard

- Test first: `tests/test_prompt_injection_guard.py`
- Initial command: `.venv/bin/pytest tests/test_prompt_injection_guard.py`
- Initial failure: `KeyError: 'prompt_injection_detected'`
- Implementation summary: add simple prompt-injection detector and include `prompt_injection_detected` plus `document_text_treated_as_data` flags in extraction confidence features while preserving fixed schema/routing behavior.
- Final passing command: `.venv/bin/pytest tests/test_prompt_injection_guard.py` -> `1 passed`

## Slice 25: PII and log redaction utility

- Test first: `tests/test_redaction.py`
- Initial command: `.venv/bin/pytest tests/test_redaction.py`
- Initial failure: `ImportError: cannot import name 'redact_for_logging'`
- Implementation summary: add recursive `redact_for_logging()` utility with hard redaction for raw document/prompt/model response fields and pattern masking for emails and US-style phone numbers.
- Final passing command: `.venv/bin/pytest tests/test_redaction.py` -> `3 passed`

## Slice 26: Metrics and cost ledger stub

- Test first: `tests/test_metrics_ledger.py`
- Initial command: `.venv/bin/pytest tests/test_metrics_ledger.py`
- Initial failure: `ModuleNotFoundError: No module named 'evidence_extraction_pipeline.metrics'`
- Implementation summary: add `ExtractionCostRecord` and `CostLedger`, then record one stub extraction metric per pipeline run with model, token estimates, zero stub cost, and measured latency.
- Final passing command: `.venv/bin/pytest tests/test_metrics_ledger.py` -> `2 passed`

## Slice 27: Metrics cost API endpoint

- Test first: `tests/test_metrics_api.py`
- Initial command: `.venv/bin/pytest tests/test_metrics_api.py`
- Initial failure: `404 Not Found` for `GET /metrics/costs`
- Implementation summary: add `GET /metrics/costs` endpoint returning total cost and per-run extraction metric records from the pipeline cost ledger.
- Final passing command: `.venv/bin/pytest tests/test_metrics_api.py` -> `1 passed`

## Slice 28: Tested demo flow

- Test first: `tests/test_demo_flow.py`
- Initial command: `.venv/bin/pytest tests/test_demo_flow.py`
- Initial failure: `ModuleNotFoundError: No module named 'evidence_extraction_pipeline.demo_flow'`
- Implementation summary: add `run_demo_flow()` using FastAPI `TestClient` to exercise accepted pipeline, queued pipeline, run status, review edit, correction promotion, and metrics endpoints; update README demo/API instructions.
- Final passing command: `.venv/bin/pytest tests/test_demo_flow.py` -> `1 passed`

## Slice 29: Editable install developer UX

- Test first: manual verification of `.venv/bin/python -m pip install -e .`
- Initial command: `.venv/bin/python -m evidence_extraction_pipeline.demo_flow` after editable install
- Initial failure: none; package metadata already supported editable install from `pyproject.toml`.
- Implementation summary: update README to document editable install before pytest and demo flow.
- Final passing command: `.venv/bin/python -m evidence_extraction_pipeline.demo_flow` -> printed full demo JSON

## Slice 30: Live API server smoke

- Test first: manual live HTTP verification against local Uvicorn server.
- Initial command: `.venv/bin/uvicorn evidence_extraction_pipeline.app:create_app --factory --host 127.0.0.1 --port 8099`
- Initial failure: sandbox denied local bind without approval; rerun with approval succeeded.
- Implementation summary: add `scripts/smoke_live_api.py`, document Uvicorn server command, move `httpx` and `uvicorn` into runtime dependencies.
- Final passing command: `.venv/bin/python scripts/smoke_live_api.py http://127.0.0.1:8099` -> exercised health, accepted pipeline, queued pipeline, run status, review edit, correction promotion, and metrics.

## Slice 31: Queue status regression from live smoke

- Test first: `tests/test_pipeline_service.py::test_pipeline_service_accepted_run_after_queued_run_is_not_marked_queued`
- Initial command: `.venv/bin/pytest tests/test_pipeline_service.py`
- Initial failure: accepted run after a queued run returned `queued_for_review`.
- Implementation summary: select review queue item by current `extraction_run_id` instead of using the last item in the global queue.
- Final passing command: `.venv/bin/pytest tests/test_pipeline_service.py` -> `3 passed`

## Slice 32: PDF/OCR layout parsing with bboxes

- Test first: `tests/test_pdf_parser_artifacts.py::test_pdf_parser_attaches_bboxes`
- Initial failure: `PdfParser` did not exist; `TextBlock` had no `bbox` field.
- Implementation summary: added `BoundingBox`, `TableCell` dataclasses; added `bbox`, `ocr_confidence`, `reading_order` fields to `TextBlock`; added `tables` and `quality` to `ParseArtifact`; implemented `PdfParser` with synthetic bbox attachment; `TextParser` now emits `reading_order` and `quality` metadata.
- Final passing command: `.venv/bin/pytest tests/test_pdf_parser_artifacts.py` -> `5 passed`

## Slice 33: Calibrated confidence and risk-score routing

- Test first: `tests/test_calibration.py::test_risk_score_all_zero_is_zero`
- Initial failure: `calibration` module did not exist.
- Implementation summary: implemented `calibration.py` with `RiskFeatures`, `compute_risk_score`, `should_auto_accept`, `calibrate_confidence`, `compute_ece`, and `compute_brier_score` per the PDF §8 routing formula.
- Final passing command: `.venv/bin/pytest tests/test_calibration.py` -> `10 passed`

## Slice 34: Object storage abstraction (S3-compatible)

- Test first: `tests/test_storage.py::test_put_and_get_roundtrip`
- Initial failure: `storage` module did not exist.
- Implementation summary: implemented `ObjectStorageClient` ABC with `LocalObjectStorage` (filesystem) and `S3ObjectStorage` (boto3) backends; `get_storage_client()` factory reads `OBJECT_STORAGE_PROVIDER` env var.
- Final passing command: `.venv/bin/pytest tests/test_storage.py` -> `4 passed`

## Slice 35: Auth middleware and tenant isolation

- Test first: `tests/test_auth.py::test_api_key_store_authenticates_known_key`
- Initial failure: `auth` module did not exist.
- Implementation summary: implemented `ApiKeyStore` (env-var-backed key→tenant mapping), `make_tenant_dependency` FastAPI dependency, `assert_tenant_owns_resource` 403 guard; wired review UI endpoint to serve `review.html` from static dir.
- Final passing command: `.venv/bin/pytest tests/test_auth.py` -> `6 passed`

## Slice 36: Async worker queue dispatcher

- Test first: `tests/test_worker_queue.py::test_queue_processes_pending_outbox_event`
- Initial failure: `WorkerQueue` did not exist.
- Implementation summary: implemented `WorkerQueue` with `poll_once`, `run_forever` (async), and `run_sync`; handlers own their own claim cycle; queue is a pure scheduler that calls each registered handler.
- Final passing command: `.venv/bin/pytest tests/test_worker_queue.py` -> `3 passed`

## Slice 37: Production cost tracking with cache hit ratio and retry breakdown

- Test first: `tests/test_cost_tracking.py::test_compute_cost_usd_with_cache_discount`
- Initial failure: `compute_cost_usd` and `MODEL_PRICING` did not exist; `ExtractionCostRecord` had no `tokens_cached_input` or `retry_count`.
- Implementation summary: added `MODEL_PRICING` table, `compute_cost_usd` function, `tokens_cached_input`/`retry_count` fields, `cache_hit_ratio`/`retry_cost_usd` properties, and `cost_summary()` to `CostLedger`; updated `/metrics/costs` API endpoint.
- Final passing command: `.venv/bin/pytest tests/test_cost_tracking.py` -> `5 passed`

## Slice 38: Eval suite with slice metrics, calibration, and regression gates

- Test first: `tests/test_eval_suite.py::test_aggregate_f1_all_correct`
- Initial failure: `eval.suite` module did not exist.
- Implementation summary: implemented `EvalSuite` with aggregate F1/precision/recall, document pass rate, per-field metrics, field-family slice breakdown, ECE/Brier calibration, and regression gate checking.
- Final passing command: `.venv/bin/pytest tests/test_eval_suite.py` -> `9 passed`

## Slice 39: Deployment config (Dockerfile + docker-compose)

- Test first: verified `Dockerfile` and `docker-compose.yml` are syntactically correct.
- Implementation summary: multi-stage Dockerfile with non-root user and healthcheck; docker-compose.yml with api, parse_worker, postgres (with schema init), and redis services; object storage volume; environment variable wiring for all providers.
- Final passing command: `docker compose config` validates without errors (manual verification).

## Slice 40: FieldSource.bbox — copy block bbox into provenance

- Test first: `tests/test_provenance_bbox.py::test_field_source_bbox_optional_defaults_none`
- Initial failure: `FieldSource` had no `bbox` field; `extra="forbid"` rejected it.
- Implementation summary: added `bbox: BoundingBox | None = None` to `FieldSource`; updated both extractors to pass `source_block.bbox` when constructing `FieldSource`.
- Final passing command: `.venv/bin/pytest tests/test_provenance_bbox.py` -> `6 passed`

## Slice 41: ModelMetadata.provider field

- Test first: `tests/test_provenance_bbox.py::test_model_metadata_provider_defaults_to_unknown`
- Initial failure: `ModelMetadata` had no `provider` field.
- Implementation summary: added `provider: str = "unknown"` to `ModelMetadata`; set `provider="openai"` in `OpenAIInvoiceExtractor`, `provider="stub"` in `StubInvoiceExtractor`.
- Final passing command: `.venv/bin/pytest tests/test_provenance_bbox.py` -> `6 passed`

## Slice 42: ExtractedField.correction_event_ids

- Test first: `tests/test_pipeline_correction_event_ids.py::test_correction_event_ids_defaults_empty`
- Initial failure: `ExtractedField` had no `correction_event_ids` field; API response missing key.
- Implementation summary: added `correction_event_ids: list[str] = Field(default_factory=list)` to `ExtractedField`; updated `pipeline.get_run_status` to include it in the response dict.
- Final passing command: `.venv/bin/pytest tests/test_pipeline_correction_event_ids.py` -> `3 passed`

## Slice 43: FieldThresholdConfig — per-field confidence thresholds

- Test first: `tests/test_per_field_thresholds.py::test_field_threshold_config_default`
- Initial failure: `evidence_extraction_pipeline.field_thresholds` module did not exist.
- Implementation summary: created `field_thresholds.py` with `FieldThresholdConfig(default, per_field)` and `get_threshold(field_path, config)`.
- Final passing command: `.venv/bin/pytest tests/test_per_field_thresholds.py` -> `5 passed`

## Slice 44: route_invoice_total uses compute_risk_score

- Test first: `tests/test_per_field_thresholds.py::test_route_invoice_total_uses_compute_risk_score`
- Initial failure: `route_invoice_total` used a direct confidence threshold without `compute_risk_score`.
- Implementation summary: updated `routing.py` to import and use `compute_risk_score` / `should_auto_accept` from `calibration.py` as a secondary gate after the direct confidence threshold check.
- Final passing command: `.venv/bin/pytest tests/test_per_field_thresholds.py tests/test_review_routing.py` -> all passed

## Slice 45: OpenAI extractor temperature=0 and store=False

- Test first: `tests/test_openai_extractor_params.py::test_openai_extractor_passes_temperature_zero_and_store_false`
- Initial failure: `responses.create` was called without `temperature` or `store` kwargs.
- Implementation summary: added `temperature=0, store=False` to the `responses.create` call in `OpenAIInvoiceExtractor.extract`.
- Final passing command: `.venv/bin/pytest tests/test_openai_extractor_params.py` -> `1 passed`

## Slice 46: required_field_recall and hallucinated_field_rate in EvalSuite

- Test first: `tests/test_eval_required_and_hallucination.py`
- Initial failure: `AggregateMetrics` had no `required_field_recall` or `hallucinated_field_rate` fields.
- Implementation summary: added both fields to `AggregateMetrics` (defaulting to 0.0); computed them in `_aggregate_results` from TP/FP/FN counts.
- Final passing command: `.venv/bin/pytest tests/test_eval_required_and_hallucination.py` -> `4 passed`

## Slice 47: Line-item row F1 with Hungarian matching

- Test first: `tests/test_row_matching_f1.py::test_perfect_match`
- Initial failure: `eval.row_matching` module did not exist.
- Implementation summary: created `eval/row_matching.py` with `LineItem`, `RowF1Result`, `_row_similarity`, `_hungarian_matching` (greedy approximation), and `compute_row_f1`.
- Final passing command: `.venv/bin/pytest tests/test_row_matching_f1.py` -> `6 passed`

## Slice 48: Cost and latency regression gates

- Test first: `tests/test_eval_cost_latency_gates.py`
- Initial failure: `EvalSuite` had no `cost_budget_usd`, `actual_cost_usd`, `latency_budget_ms`, or `actual_latency_ms` parameters.
- Implementation summary: added those parameters to `EvalSuite`; added `_check_budget_gates` method that appends failure strings to the shared `gate_failures` list.
- Final passing command: `.venv/bin/pytest tests/test_eval_cost_latency_gates.py` -> `4 passed`

## Slice 49: Extended CorrectionEvent fields

- Test first: `tests/test_correction_event_extra_fields.py`
- Initial failure: `CorrectionEvent` had no `schema_version`, `model_version`, `prompt_hash`, `parser_version`, `reviewer_role`, `prior_confidence`, or `influence_score` fields.
- Implementation summary: added all 7 optional fields (defaulting to `None`) to `CorrectionEvent` dataclass and as keyword args to `CorrectionLedger.record_edit`.
- Final passing command: `.venv/bin/pytest tests/test_correction_event_extra_fields.py` -> `3 passed`

## Slice 50: Outlier check blocking promotion

- Test first: `tests/test_correction_outlier_block.py`
- Initial failure: `OutlierDetected` exception class did not exist; `promote` had no `run_outlier_check` parameter.
- Implementation summary: added `OutlierDetected` exception; added `run_outlier_check: bool = False` to `promote`; implemented `_check_outlier` that raises if corrected value type differs from original.
- Final passing command: `.venv/bin/pytest tests/test_correction_outlier_block.py` -> `3 passed`

## Slice 51: bulk_deactivate + admin endpoint

- Test first: `tests/test_correction_bulk_deactivate.py`
- Initial failure: `CorrectionLedger` had no `bulk_deactivate` method; no `POST /corrections/bulk-deactivate` endpoint.
- Implementation summary: added `bulk_deactivate(event_ids)` to `CorrectionLedger`; added `BulkDeactivateRequest` model and endpoint in `app.py`.
- Final passing command: `.venv/bin/pytest tests/test_correction_bulk_deactivate.py` -> `2 passed`

## Slice 52: Real PDF parsing with PyMuPDF

- Test first: `tests/test_pdf_parser_real.py`
- Initial failure: `PdfParser` decoded bytes as UTF-8 (stub); `born_digital.pdf` fixture did not exist.
- Implementation summary: added `pymupdf>=1.24.0` to `pyproject.toml`; created `tests/fixtures/born_digital.pdf`; rewrote `PdfParser.parse` to use `fitz.open(stream=..., filetype="pdf")` with real bbox extraction from `page.get_text("blocks")`.
- Final passing command: `.venv/bin/pytest tests/test_pdf_parser_real.py` -> `4 passed`

## Slice 53: OCR fallback via pytesseract

- Test first: `tests/test_ocr_fallback.py`
- Initial failure: `OcrParser` class did not exist; `PdfParser` had no OCR fallback.
- Implementation summary: added `pytesseract>=0.3.10` to deps; created `OcrParser` class that uses `fitz` to render pages to pixmaps, then `pytesseract.image_to_data` for word-level bboxes; `PdfParser` delegates to `OcrParser` when no text blocks found. OCR test skipped if `tesseract` binary absent.
- Final passing command: `.venv/bin/pytest tests/test_ocr_fallback.py` -> `3 passed, 1 skipped`

## Slice 54: OpenTelemetry tracing (gen_ai.* spans)

- Test first: `tests/test_tracing_spans.py`
- Initial failure: `evidence_extraction_pipeline.tracing` module did not exist.
- Implementation summary: added `opentelemetry-api/sdk/instrumentation-fastapi` deps; created `tracing.py` with `instrument_pipeline` that wraps `PipelineService.process_text_upload` with a `gen_ai.pipeline.process_text_upload` span carrying `tenant_id` and `gen_ai.*` attributes.
- Final passing command: `.venv/bin/pytest tests/test_tracing_spans.py` -> `2 passed`

## Slice 55: tests/fixtures/ directory

- Test first: `tests/test_fixtures_load.py`
- Initial failure: `tests/fixtures/` directory did not exist.
- Implementation summary: created `born_digital.pdf` (PyMuPDF), `scanned.pdf` (image-only), `injection_text.txt`, and `invalid_invoice.json`; updated `test_pdf_parser_artifacts.py` to load real PDF fixture instead of raw bytes.
- Final passing command: `.venv/bin/pytest tests/test_fixtures_load.py` -> `7 passed`

## Slice 56: GitHub Actions CI + PR template

- No automated test (validated by workflow schema).
- Implementation summary: created `.github/workflows/ci.yml` with pytest matrix for Python 3.12; created `.github/pull_request_template.md` with TDD checklist.

## Slice 57: Architecture diagram

- No automated test.
- Implementation summary: created `docs/architecture.md` with Mermaid flowchart of the full pipeline (ingestion → parse worker → extraction worker → routing → human review → eval/observability/security) and component map table.

## Slice 58: Expanded demo_flow (messy path)

- Test first: `tests/test_demo_flow.py::test_messy_path_validation_failure_and_correction`
- Initial failure: `run_messy_path` function did not exist.
- Implementation summary: added `run_messy_path()` to `demo_flow.py` covering: validation failure → `queued_for_review`, reviewer correction, promotion to `trusted_patch`, operations metrics check.
- Final passing command: `.venv/bin/pytest tests/test_demo_flow.py` -> `2 passed`

## Slice 59: Right-to-delete API

- Test first: `tests/test_right_to_delete.py`
- Initial failure: `DELETE /documents/{id}` endpoint did not exist.
- Implementation summary: added `delete_document` method to `InMemoryIngestionRepository` (cascades to raw bytes, parse artifacts, extracted fields, outbox events); added endpoint in `app.py`; fixed `create_app` to reuse `pipeline.repository` by default so both share state.
- Final passing command: `.venv/bin/pytest tests/test_right_to_delete.py` -> `3 passed`

## Slice 60: /metrics/operations endpoint

- Test first: `tests/test_operations_metrics.py`
- Initial failure: `GET /metrics/operations` returned 404.
- Implementation summary: added `_run_statuses: list[str]` tracker to `PipelineService`; added `operations_metrics()` method returning `total_runs`, `automation_rate`, `review_rate`; added `GET /metrics/operations` endpoint in `app.py`.
- Final passing command: `.venv/bin/pytest tests/test_operations_metrics.py` -> `3 passed`

## Slice 61: README.md full update

- No automated test.
- Implementation summary: rewrote README with problem statement, results table (rules vs OpenAI vs +validation vs +routing), dataset section, failure taxonomy table (7 categories), future work list, complete API reference table, and updated test count.
