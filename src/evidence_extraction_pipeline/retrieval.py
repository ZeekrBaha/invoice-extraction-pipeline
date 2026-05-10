from dataclasses import dataclass
from typing import Any

from evidence_extraction_pipeline.corrections import CorrectionLedger


@dataclass(frozen=True)
class TrustedPatch:
    correction_event_id: str
    field_path: str
    original_value: Any
    corrected_value: Any
    reason_code: str
    trust_score: float


class TrustedPatchRetriever:
    def __init__(self, ledger: CorrectionLedger):
        self.ledger = ledger

    def for_field_path(self, field_path: str) -> list[TrustedPatch]:
        return [
            TrustedPatch(
                correction_event_id=event.id,
                field_path=event.field_path,
                original_value=event.original_value,
                corrected_value=event.corrected_value,
                reason_code=event.reason_code,
                trust_score=event.trust_score,
            )
            for event in self.ledger.events
            if event.promotion_status == "trusted_patch" and event.field_path == field_path
        ]
