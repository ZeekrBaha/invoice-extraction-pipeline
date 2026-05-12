from dataclasses import dataclass
from typing import Any

from evidence_extraction_pipeline.corrections import CorrectionEvent, CorrectionLedger


@dataclass(frozen=True)
class TrustedPatch:
    correction_event_id: str
    field_path: str
    original_value: Any
    corrected_value: Any
    reason_code: str
    trust_score: float


class TrustedPatchRetriever:
    def __init__(self, source: Any):
        self.source = source

    def for_field_path(self, field_path: str) -> list[TrustedPatch]:
        events = self._events_for_field_path(field_path)
        return [
            TrustedPatch(
                correction_event_id=event.id,
                field_path=event.field_path,
                original_value=event.original_value,
                corrected_value=event.corrected_value,
                reason_code=event.reason_code,
                trust_score=event.trust_score,
            )
            for event in events
        ]

    def _events_for_field_path(self, field_path: str) -> list[CorrectionEvent]:
        if hasattr(self.source, "list_trusted_correction_events"):
            return self.source.list_trusted_correction_events(field_path=field_path)
        if isinstance(self.source, CorrectionLedger):
            return [
                event
                for event in self.source.events
                if event.promotion_status == "trusted_patch" and event.field_path == field_path
            ]
        return []
