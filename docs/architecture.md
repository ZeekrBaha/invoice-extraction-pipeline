# Architecture

## Pipeline Overview

```mermaid
flowchart TD
    Client([HTTP Client]) -->|POST /pipeline/text\nor POST /ingest| API[FastAPI App]

    subgraph Ingestion
        API -->|ingest_upload| IS[IngestionService]
        IS -->|save + outbox event| DB[(InMemory / Postgres\nRepository)]
    end

    subgraph Parse Worker
        DB -->|claim pending outbox| PW[ParseWorker]
        PW -->|TextParser / PdfParser / OcrParser| PA[ParseArtifact\n+ BoundingBox]
        PA --> DB
    end

    subgraph Extraction Worker
        DB -->|get parse artifact| EW[ExtractionWorker]
        EW -->|StubExtractor\nor OpenAI Responses API| Fields[ExtractedField list\n+ FieldSource + bbox]
        Fields -->|route_invoice_total\n compute_risk_score| Router{Routing}
        Router -->|auto_accepted| DB
        Router -->|needs_review| RQ[ReviewQueue]
    end

    subgraph Human Review
        RQ -->|GET /review| UI[Review UI\nreview.html]
        UI -->|POST /review/{id}/fields/.../edit| CL[CorrectionLedger]
        CL -->|promote| TP[TrustedPatch\nRetriever]
        TP --> EW
    end

    subgraph Eval & Observability
        DB -->|EvalSuite| ES[EvalSuite\nF1 + ECE + row-matching]
        API -->|gen_ai.* OTel spans| OTel[OpenTelemetry\nCollector]
        API -->|GET /metrics/costs\nGET /metrics/operations| Metrics[CostLedger\nOperationsMetrics]
    end

    subgraph Security
        API -->|ApiKeyStore\nmake_tenant_dependency| Auth[Auth / Tenant Guard]
        Auth -->|403| Forbidden([403 Forbidden])
    end
```

## Key Design Decisions

| Decision | Rationale |
|---|---|
| Transactional outbox pattern | Guarantees parse events are never lost even if the worker crashes mid-flight. |
| `SELECT ... FOR UPDATE SKIP LOCKED` | Allows N parse workers to run safely in parallel without double-processing. |
| `FieldSource.bbox` optional | Text uploads have no bbox; PDF uploads carry real page coordinates. |
| `compute_risk_score` in routing | Combines confidence, evidence presence, validator failure, and business impact into a single gated decision. |
| `store=False` on OpenAI calls | Prevents document contents from being used in OpenAI training (supply-chain / privacy requirement). |
| OTel `gen_ai.*` span attributes | Follows the OpenTelemetry GenAI semantic conventions for cross-vendor observability. |
| Hungarian row matching | Optimal assignment for line-item F1 without order-sensitivity bias. |

## Component Map

```
src/evidence_extraction_pipeline/
├── app.py                  FastAPI routes
├── ingestion.py            IngestionService + InMemoryIngestionRepository
├── parsing.py              TextParser, PdfParser (PyMuPDF), OcrParser (pytesseract)
├── extraction/
│   ├── stub_invoice_extractor.py
│   └── openai_invoice_extractor.py
├── provenance.py           FieldSource (+ bbox), ModelMetadata (+ provider), ExtractedField
├── routing.py              route_invoice_total + validate_invoice_totals
├── calibration.py          compute_risk_score, should_auto_accept, ECE, Brier
├── field_thresholds.py     FieldThresholdConfig, get_threshold
├── corrections.py          CorrectionLedger, CorrectionEvent, OutlierDetected
├── review_queue.py         ReviewQueueService
├── retrieval.py            TrustedPatchRetriever
├── metrics.py              CostLedger, ExtractionCostRecord, MODEL_PRICING
├── tracing.py              OTel gen_ai.* instrumentation
├── auth.py                 ApiKeyStore, make_tenant_dependency
├── storage.py              LocalObjectStorage, S3ObjectStorage
├── security.py             detect_prompt_injection
├── pipeline.py             PipelineService (orchestrator)
├── workers/
│   ├── parse_worker.py
│   ├── extraction_worker.py
│   └── queue.py            WorkerQueue dispatcher
├── eval/
│   ├── runner.py           evaluate_case, EvalCase, GoldField
│   ├── suite.py            EvalSuite, AggregateMetrics, SliceMetrics
│   ├── matchers.py         money_match, exact_match, invoice_id_match
│   └── row_matching.py     compute_row_f1, Hungarian matching
└── db/
    ├── schema.sql           Postgres schema with RLS
    └── postgres_repository.py
```
