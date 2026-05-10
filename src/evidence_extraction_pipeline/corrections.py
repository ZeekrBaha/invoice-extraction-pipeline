from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import NAMESPACE_URL, uuid5

from evidence_extraction_pipeline.provenance import ExtractedField


PromotionStatus = Literal["quarantined", "trusted_patch", "training_candidate", "retracted"]


class OutlierDetected(Exception):
    pass


@dataclass(frozen=True)
class CorrectionEvent:
    id: str
    tenant_id: str
    extracted_field_id: str
    field_path: str
    original_value: Any
    corrected_value: Any
    source: dict[str, Any] | None
    reviewer_id: str
    reason_code: str
    promotion_status: PromotionStatus
    trust_score: float
    created_at: datetime
    schema_version: str | None = None
    model_version: str | None = None
    prompt_hash: str | None = None
    parser_version: str | None = None
    reviewer_role: str | None = None
    prior_confidence: float | None = None
    influence_score: float | None = None


@dataclass
class CorrectionLedger:
    events: list[CorrectionEvent] = field(default_factory=list)

    def record_edit(
        self,
        *,
        tenant_id: str,
        extracted_field_id: str,
        extracted_field: ExtractedField,
        corrected_value: Any,
        reviewer_id: str,
        reason_code: str,
        schema_version: str | None = None,
        model_version: str | None = None,
        prompt_hash: str | None = None,
        parser_version: str | None = None,
        reviewer_role: str | None = None,
        prior_confidence: float | None = None,
        influence_score: float | None = None,
    ) -> CorrectionEvent:
        if corrected_value == extracted_field.value_normalized:
            raise ValueError("corrected value must differ from original value")

        created_at = datetime.now(UTC)
        event = CorrectionEvent(
            id=str(
                uuid5(
                    NAMESPACE_URL,
                    f"{tenant_id}:{extracted_field_id}:{reviewer_id}:{created_at.isoformat()}",
                )
            ),
            tenant_id=tenant_id,
            extracted_field_id=extracted_field_id,
            field_path=extracted_field.field_path,
            original_value=extracted_field.value_normalized,
            corrected_value=corrected_value,
            source=extracted_field.source.model_dump() if extracted_field.source else None,
            reviewer_id=reviewer_id,
            reason_code=reason_code,
            promotion_status="quarantined",
            trust_score=1.0,
            created_at=created_at,
            schema_version=schema_version,
            model_version=model_version,
            prompt_hash=prompt_hash,
            parser_version=parser_version,
            reviewer_role=reviewer_role,
            prior_confidence=prior_confidence,
            influence_score=influence_score,
        )
        self.events.append(event)
        return event

    def promote(
        self,
        event_id: str,
        *,
        promotion_status: PromotionStatus,
        run_outlier_check: bool = False,
    ) -> CorrectionEvent:
        for index, event in enumerate(self.events):
            if event.id == event_id:
                if run_outlier_check:
                    self._check_outlier(event)
                promoted = replace(event, promotion_status=promotion_status)
                self.events[index] = promoted
                return promoted
        raise KeyError(f"correction event not found: {event_id}")

    def bulk_deactivate(self, event_ids: list[str]) -> list[CorrectionEvent]:
        retracted: list[CorrectionEvent] = []
        for index, event in enumerate(self.events):
            if event.id in event_ids:
                deactivated = replace(event, promotion_status="retracted")
                self.events[index] = deactivated
                retracted.append(deactivated)
        return retracted

    def _check_outlier(self, event: CorrectionEvent) -> None:
        orig = event.original_value
        corr = event.corrected_value
        if type(orig) != type(corr):
            raise OutlierDetected(
                f"corrected value type {type(corr).__name__!r} differs from "
                f"original type {type(orig).__name__!r}"
            )
