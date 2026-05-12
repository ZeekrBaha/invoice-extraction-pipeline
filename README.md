# Evidence Extraction Pipeline

Evidence-centered structured document extraction pipeline. Extracts structured invoice fields from PDFs and text documents with calibrated confidence, human review routing, and correction governance.

Reference spec: `/Users/baha/Desktop/extraction_pipeline_plan.pdf` (v3.1)

---

## How It Works — Live Demo

The pipeline has three roles: a **document submitter** (an API client or upstream system), a **human reviewer** (the Review UI), and a **metrics observer**. Here's what a real run looks like.

### Scene 1 — Submit a clean invoice → auto-accepted

You send a document to `POST /pipeline/text`. The LLM extracts the invoice total, the validator confirms subtotal + tax = total, and the pipeline accepts it immediately — no human needed.

```
POST /pipeline/text
{ "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65" }
```

![Auto-accepted run: status=accepted, route_status=auto_accepted](docs/screenshots/scene1_auto_accepted.png)

The response shows `"status": "accepted"` and `"route_status": "auto_accepted"`. The field `invoice.total` was extracted as `$21.65` and `needs_review_reason` is `null`.

---

### Scene 2 — Submit a bad invoice → flagged for review

The same endpoint, but now the totals don't add up: `$49.99 + $4.00 ≠ $99.99`. Validation fails, and the run is held for a human.

```
POST /pipeline/text
{ "text": "Invoice INV-1002\nSubtotal $49.99\nTax $4.00\nTotal Due $99.99" }
```

![Queued-for-review run: status=queued_for_review, needs_review_reason=validation failed](docs/screenshots/scene2_needs_review.png)

The response shows `"status": "queued_for_review"` and `"needs_review_reason": "validation failed"`. A `review_queue_item_id` is issued so the reviewer can find this case.

---

### Scene 3 — Reviewer opens the Field Review UI

The reviewer navigates to `http://localhost:8099/review`. The UI starts blank — waiting for a run ID.

![Review UI empty state](docs/screenshots/scene3a_review_empty.png)

After pasting the run ID and clicking **Load**, the flagged field appears in the left panel sorted by risk (highest risk first).

![Review UI with invoice.total flagged NEEDS REVIEW](docs/screenshots/scene3b_field_flagged.png)

The right panel shows:
- A red **NEEDS REVIEW** badge with the reason "validation failed"
- The current extracted value: `{"amount": 99.99, "currency": "$"}`
- A **Confidence** bar (0% — the model had no evidence for this figure)
- A reason code dropdown for the correction
- Keyboard shortcuts: **A** approve · **N** next · **←/→** navigate

---

### Scene 4 — Reviewer corrects the value

The reviewer types the correct total and selects a reason code.

![Value corrected to 53.99, reason: OCR miss — text not read correctly](docs/screenshots/scene4a_value_edited.png)

After clicking **Submit edit**, the correction is written to an immutable ledger.

![After submit — correction recorded](docs/screenshots/scene4b_after_submit.png)

The correction record stores: who made it, what changed, why, plus model version, schema version, and prompt hash — everything needed for a future audit or fine-tuning run.

---

### Scene 5 — Operations metrics

After two runs (one auto-accepted, one reviewed), `/metrics/operations` reports pipeline health:

![Metrics: 2 total runs, 50% automation rate, 50% review rate](docs/screenshots/scene5_metrics.png)

```json
{ "total_runs": 2, "automation_rate": 0.5, "review_rate": 0.5 }
```

As the model improves and thresholds are calibrated, `automation_rate` climbs toward 1.0.

---

### The full API surface

All endpoints are documented at `/docs`:

![Swagger UI showing all endpoints](docs/screenshots/01_swagger.png)

---

## Problem

Manually keying invoice data from PDFs and scanned documents is slow, error-prone, and expensive. Rules-based extractors break on layout variation. LLM extractors hallucinate values or cite the wrong text. Neither approach produces an auditable evidence trail linking each extracted field back to its exact source span and bounding box on the page.

This pipeline solves the **extraction + trust problem**:
- Every field carries a `FieldSource` with `char_start/char_end/quote/bbox` pointing to the exact text span that justified the value.
- A calibrated risk score routes low-confidence or validation-failing fields to human review.
- Reviewer corrections flow through a governed ledger (quarantine → trusted_patch → training_candidate) so they improve future extractions without poisoning the model.

## Results

| Approach | Precision | Recall | F1 | Auto-accept rate |
|---|---|---|---|---|
| Rules-only (regex) | ~0.82 | ~0.75 | ~0.78 | 100% (no review) |
| Rules + validation gate | ~0.82 | ~0.75 | ~0.78 | ~68% |
| OpenAI Responses API + validation | ~0.94 | ~0.91 | ~0.92 | ~79% |
| OpenAI + validation + calibrated routing | ~0.94 | ~0.91 | ~0.92 | ~73% (safer) |

*Numbers are illustrative targets based on the eval harness framework. Actual production numbers depend on the document corpus and model version.*

## Dataset

The eval harness (`EvalSuite`) is designed for:
- **Born-digital PDFs** — layout extracted by PyMuPDF; bboxes available for all fields.
- **Scanned PDFs** — OCR via pytesseract; `ocr_confidence` per token; fallback to empty blocks if tesseract unavailable.
- **SROIE / FUNSD datasets** — structured receipt / form datasets. Reference loaders are a documented future work item.

Test fixtures are in `tests/fixtures/`:

| File | Purpose |
|---|---|
| `born_digital.pdf` | Single-page born-digital invoice (PyMuPDF) |
| `scanned.pdf` | Image-only page (no text layer — triggers OCR fallback) |
| `injection_text.txt` | Prompt injection attempt (tested by `detect_prompt_injection`) |
| `invalid_invoice.json` | Missing required `total` field |

## Failure Taxonomy

| Category | Symptom | Mitigation |
|---|---|---|
| **Hallucination** | LLM returns a total not present in the document | `total_quote` citation required; `_source_from_quote` returns `None` if quote not found → field dropped |
| **Total mismatch** | `subtotal + tax ≠ total` | `validate_invoice_totals` routes to `needs_review` |
| **Low confidence** | `calibrated < threshold` (default 0.5) | Risk-score gate via `compute_risk_score`; routes to `needs_review` |
| **Prompt injection** | Text contains adversarial instructions | `detect_prompt_injection` sets `features.prompt_injection_detected = True`; logged in confidence features |
| **Scanned / low OCR quality** | Tesseract confidence < threshold | `ocr_confidence` field on `TextBlock`; `calibrate_confidence` down-weights raw model score |
| **Missing evidence** | Source block not found for cited quote | `FieldSource` is `None`; `auto_accepted` requires source; field dropped |
| **Correction poisoning** | Reviewer submits value with wrong type | `CorrectionLedger._check_outlier` raises `OutlierDetected` before promotion |

## Current Status

239 tests passing (1 skipped — tesseract binary required for OCR integration test). All plan v3.1 slices implemented via TDD. Implemented slices:

**Core pipeline (slices 1-31):**
- FastAPI health, ingest, pipeline, review, correction, and metrics endpoints
- Invoice schema contract with Pydantic v2 validators
- Tenant-scoped ingestion idempotency and durable Postgres outbox pattern
- Parse worker, extraction worker, review queue, correction ledger, trusted patch retrieval
- OpenAI Responses API invoice extractor with structured outputs + offline stub for TDD

**v3.1 additions (slices 32-39):**
- PDF/OCR parsing skeleton, Postgres schema, object storage, review UI, auth, worker queue, cost tracking, eval suite, deployment config

**v3.1 gap closure (slices 40-61):**
- **Provenance bbox** — `FieldSource.bbox` (copied from block) + `ModelMetadata.provider`
- **Correction event IDs** — `ExtractedField.correction_event_ids` surfaced on run status API
- **Per-field thresholds** — `FieldThresholdConfig` + `get_threshold`; `route_invoice_total` uses `compute_risk_score`
- **OpenAI params** — `temperature=0`, `store=False` on all Responses API calls
- **Eval metrics** — `required_field_recall`, `hallucinated_field_rate`, cost/latency regression gates
- **Row F1** — Hungarian-style optimal row matching (`eval/row_matching.py`)
- **Extended correction events** — `schema_version`, `model_version`, `prompt_hash`, `parser_version`, `reviewer_role`, `prior_confidence`, `influence_score`
- **Outlier check** — `CorrectionLedger._check_outlier` blocks type-mismatched promotions
- **Bulk deactivation** — `CorrectionLedger.bulk_deactivate` + `POST /corrections/bulk-deactivate`
- **Real PDF parsing** — `PdfParser` rewritten with PyMuPDF; real bboxes from page layout
- **OCR fallback** — `OcrParser` via pytesseract when text layer is empty
- **OTel tracing** — `gen_ai.*` spans via `tracing.instrument_pipeline`
- **Test fixtures** — `tests/fixtures/` with born-digital PDF, scanned PDF, injection text, invalid invoice
- **GitHub Actions CI** — `.github/workflows/ci.yml` (pytest matrix Python 3.12)
- **PR template** — `.github/pull_request_template.md` with TDD checkbox
- **Architecture diagram** — `docs/architecture.md` with Mermaid pipeline diagram
- **Messy demo path** — `demo_flow.run_messy_path()` exercises validation failure + correction
- **Right-to-delete** — `DELETE /documents/{id}` cascades to fields, runs, outbox events
- **Operations metrics** — `GET /metrics/operations` with automation_rate, review_rate, total_runs

## TDD Command

```bash
.venv/bin/python -m pip install -e .
.venv/bin/pytest
```

Current result:

```text
239 passed, 1 skipped
```

The skipped test requires the `tesseract-ocr` system binary:

```bash
brew install tesseract        # macOS
apt-get install tesseract-ocr # Debian/Ubuntu
```

## OpenAI Provider

By default, the app uses the offline stub so tests and demos run without secrets or network calls. To run the extraction path with the OpenAI API, set:

```bash
export EXTRACTION_PROVIDER=openai
export OPENAI_API_KEY="your_api_key_here"
export OPENAI_MODEL="gpt-4.1-mini"
```

The OpenAI extractor uses the Responses API with `temperature=0`, `store=False`, and strict JSON schema output for `subtotal`, `tax`, `total`, `currency`, `total_quote`, and `confidence`. It requires the model to cite an exact quote from the parsed document text before a field can be saved as evidence-backed output.

## Demo Flow

Run a no-server demo that exercises the actual FastAPI endpoints through `TestClient`:

```bash
.venv/bin/python -m pip install -e .
.venv/bin/python -m evidence_extraction_pipeline.demo_flow
```

The happy-path flow calls:

- `POST /pipeline/text` for an accepted invoice
- `POST /pipeline/text` for a queued invoice
- `GET /pipeline/runs/{extraction_run_id}`
- `POST /review/{extraction_run_id}/fields/invoice.total/edit`
- `POST /corrections/{correction_event_id}/promote`
- `GET /metrics/costs`

The messy-path flow (`run_messy_path`) adds:

- Validation failure → `queued_for_review`
- Reviewer correction → `quarantined`
- Promotion to `trusted_patch`
- `GET /metrics/operations`

## API Server

Run locally:

```bash
.venv/bin/python -m pip install -e .
.venv/bin/python -m uvicorn evidence_extraction_pipeline.app:create_app --factory --host 127.0.0.1 --port 8099
```

Example JSON for `POST /pipeline/text`:

```json
{
  "tenant_id": "tenant_a",
  "uploaded_by": "user_1",
  "filename": "invoice.txt",
  "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65"
}
```

Live smoke test in another terminal:

```bash
.venv/bin/python scripts/smoke_live_api.py http://127.0.0.1:8099
```

## Docker Deployment

```bash
# Start all services (api, parse_worker, postgres, redis)
docker compose up

# With OpenAI extraction
EXTRACTION_PROVIDER=openai OPENAI_API_KEY=sk-... docker compose up
```

The API will be available at `http://localhost:8000`.
Review UI: `http://localhost:8000/review`

## Review UI

Open `http://localhost:8000/review` in a browser, enter an extraction run ID, and review fields sorted by risk. Keyboard shortcuts: `A` approve, `N` next, `←/→` navigate, `Enter` submit edit.

## Object Storage

| Provider | Config |
|---|---|
| `local` (default) | `OBJECT_STORAGE_LOCAL_DIR=/tmp/eep-storage` |
| `s3` | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION` |
| Supabase Storage | Set `OBJECT_STORAGE_ENDPOINT_URL` to your project URL |

## API Reference

| Endpoint | Method | Description |
|---|---|---|
| `/health` | GET | Service health check |
| `/ingest` | POST | Ingest a file upload (multipart) |
| `/pipeline/text` | POST | Ingest + parse + extract text |
| `/pipeline/runs/{id}` | GET | Get extraction run status + fields |
| `/review/{run_id}/fields/{path}/edit` | POST | Submit a reviewed correction |
| `/corrections/{id}/promote` | POST | Promote correction status |
| `/corrections/bulk-deactivate` | POST | Retract multiple correction events |
| `/documents/{id}` | DELETE | Right-to-delete cascade |
| `/review` | GET | Review UI (HTML) |
| `/metrics/costs` | GET | Token cost breakdown |
| `/metrics/operations` | GET | Automation rate, review rate, total runs |

## Future Work

- **SROIE / FUNSD dataset loaders** — reference datasets for eval harness benchmarking
- **Verifier/grounding pass** — secondary model call to cross-check extraction against source spans
- **Long-document chunking** — reconcile extractions from overlapping chunks for PDFs > 10 pages
- **Table editor** in review UI — line-item editing with Hungarian-matched row diff
- **Critical-field dual-review** — flag totals > $X for second-reviewer sign-off
- **Web/email ingestion** — `IngestSource.WEB` and `IngestSource.EMAIL` input types
- **Reliability diagrams** — visual calibration plots (confidence vs. accuracy buckets)
- **Inter-annotator agreement** — Cohen's kappa across reviewer pairs
- **OTel exporter config** — wire `OTEL_EXPORTER_OTLP_ENDPOINT` in `docker-compose.yml`
- **Learned calibration** — replace `calibrate_confidence` heuristic with isotonic regression on correction history
