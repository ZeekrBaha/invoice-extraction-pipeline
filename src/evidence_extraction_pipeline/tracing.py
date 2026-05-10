"""OpenTelemetry tracing instrumentation using gen_ai.* span conventions."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from opentelemetry import trace
from opentelemetry.trace import Tracer, TracerProvider

if TYPE_CHECKING:
    from evidence_extraction_pipeline.pipeline import PipelineService


def _get_tracer(provider: TracerProvider | None = None) -> Tracer:
    p = provider or trace.get_tracer_provider()
    return p.get_tracer("evidence_extraction_pipeline", schema_url="https://opentelemetry.io/schemas/1.27.0")


def instrument_pipeline(
    service: "PipelineService",
    *,
    tracer_provider: TracerProvider | None = None,
) -> None:
    """Wrap PipelineService.process_text_upload with a gen_ai tracing span."""
    tracer = _get_tracer(tracer_provider)
    original = service.process_text_upload

    def traced_process_text_upload(
        *,
        tenant_id: str,
        uploaded_by: str,
        filename: str,
        text: str,
    ) -> Any:
        with tracer.start_as_current_span("gen_ai.pipeline.process_text_upload") as span:
            span.set_attribute("tenant_id", tenant_id)
            span.set_attribute("gen_ai.operation.name", "extract")
            span.set_attribute("gen_ai.system", "evidence_extraction_pipeline")
            span.set_attribute("gen_ai.request.filename", filename)
            result = original(
                tenant_id=tenant_id,
                uploaded_by=uploaded_by,
                filename=filename,
                text=text,
            )
            span.set_attribute("gen_ai.response.status", result.status)
            span.set_attribute("gen_ai.usage.extracted_fields", result.extracted_field_count)
            return result

    service.process_text_upload = traced_process_text_upload  # type: ignore[method-assign]
