"""Slice 40/41: FieldSource.bbox and ModelMetadata.provider."""
import pytest
from pydantic import ValidationError

from evidence_extraction_pipeline.parsing import BoundingBox
from evidence_extraction_pipeline.provenance import (
    Confidence,
    ExtractedField,
    FieldSource,
    ModelMetadata,
)


def _make_source(**kwargs) -> FieldSource:
    defaults = dict(
        document_version_id="docv_1",
        parse_artifact_id="parse_1",
        page_number=1,
        block_id="p1-b1",
        char_start=0,
        char_end=5,
        quote="Total",
    )
    return FieldSource(**{**defaults, **kwargs})


def _make_model(**kwargs) -> ModelMetadata:
    defaults = dict(
        extract_model="gpt-4.1-mini",
        prompt_hash="sha256:abc",
    )
    return ModelMetadata(**{**defaults, **kwargs})


def test_field_source_bbox_optional_defaults_none():
    source = _make_source()
    assert source.bbox is None


def test_field_source_bbox_can_be_set():
    bbox = BoundingBox(x0=10.0, y0=20.0, x1=200.0, y1=35.0)
    source = _make_source(bbox=bbox)
    assert source.bbox == bbox


def test_field_source_bbox_dict_coerced():
    source = _make_source(bbox={"x0": 10.0, "y0": 20.0, "x1": 200.0, "y1": 35.0})
    assert source.bbox.x0 == 10.0
    assert source.bbox.y1 == 35.0


def test_model_metadata_provider_defaults_to_unknown():
    model = _make_model()
    assert model.provider == "unknown"


def test_model_metadata_provider_can_be_set():
    model = _make_model(provider="openai")
    assert model.provider == "openai"


def test_model_metadata_provider_stub():
    model = _make_model(provider="stub")
    assert model.provider == "stub"
