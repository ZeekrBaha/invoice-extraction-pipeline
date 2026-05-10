"""Slice 54: OpenTelemetry tracing (gen_ai.* spans through the pipeline)."""
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.sdk.trace.export import SimpleSpanProcessor


def _setup_tracer() -> tuple[TracerProvider, InMemorySpanExporter]:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return provider, exporter


def test_pipeline_emits_gen_ai_span():
    from evidence_extraction_pipeline.tracing import instrument_pipeline
    from evidence_extraction_pipeline.pipeline import PipelineService

    provider, exporter = _setup_tracer()
    trace.set_tracer_provider(provider)

    service = PipelineService()
    instrument_pipeline(service, tracer_provider=provider)

    service.process_text_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="inv.txt",
        text="Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
    )

    spans = exporter.get_finished_spans()
    span_names = [s.name for s in spans]
    assert any("gen_ai" in name or "pipeline" in name for name in span_names)


def test_tracing_span_has_tenant_attribute():
    from evidence_extraction_pipeline.tracing import instrument_pipeline
    from evidence_extraction_pipeline.pipeline import PipelineService

    provider, exporter = _setup_tracer()
    trace.set_tracer_provider(provider)

    service = PipelineService()
    instrument_pipeline(service, tracer_provider=provider)

    service.process_text_upload(
        tenant_id="tenant_xyz",
        uploaded_by="user_1",
        filename="inv.txt",
        text="Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
    )

    spans = exporter.get_finished_spans()
    attrs = {k: v for s in spans for k, v in (s.attributes or {}).items()}
    assert "tenant_id" in attrs or any("tenant" in k for k in attrs)
