from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator

from evidence_extraction_pipeline.parsing import BoundingBox


class FieldSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_version_id: str = Field(min_length=1)
    parse_artifact_id: str = Field(min_length=1)
    page_number: int = Field(ge=1)
    block_id: str = Field(min_length=1)
    char_start: int = Field(ge=0)
    char_end: int = Field(gt=0)
    quote: str = Field(min_length=1)
    bbox: BoundingBox | None = None

    @model_validator(mode="after")
    def validate_char_range(self) -> "FieldSource":
        if self.char_end <= self.char_start:
            raise ValueError("char_end must be greater than char_start")
        return self


class ModelMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    extract_model: str = Field(min_length=1)
    verify_model: str | None = None
    prompt_hash: str = Field(pattern=r"^sha256:.+")
    few_shot_ids: list[str] = Field(default_factory=list)
    provider: str = "unknown"


class Confidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    raw: float = Field(ge=0, le=1)
    calibrated: float = Field(ge=0, le=1)
    features: dict[str, Any] = Field(default_factory=dict)


class ExtractedField(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field_path: str = Field(min_length=1)
    value_raw: Any
    value_normalized: Any
    schema_type: str = Field(min_length=1)
    schema_version: str = Field(min_length=1)
    source: FieldSource | None
    model: ModelMetadata
    confidence: Confidence
    validation_failures: list[str] = Field(default_factory=list)
    route_status: Literal["auto_accepted", "needs_review", "rejected"]
    needs_review_reason: str | None = None
    correction_event_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_auto_acceptance_has_evidence(self) -> "ExtractedField":
        if self.route_status == "auto_accepted" and self.source is None:
            raise ValueError("auto-accepted fields require source evidence")
        return self

    @computed_field
    @property
    def is_review_required(self) -> bool:
        return self.route_status == "needs_review" or bool(self.validation_failures)

    @computed_field
    @property
    def provenance_key(self) -> str | None:
        if self.source is None:
            return None
        return (
            f"{self.source.document_version_id}:"
            f"{self.source.parse_artifact_id}:"
            f"{self.source.block_id}:"
            f"{self.source.char_start}:"
            f"{self.source.char_end}"
        )
