"""Slice 52: Real PDF parsing with PyMuPDF — bboxes from page layout."""
from pathlib import Path
import pytest

FIXTURE = Path(__file__).parent / "fixtures" / "born_digital.pdf"


def test_real_pdf_parser_extracts_text_blocks():
    from evidence_extraction_pipeline.parsing import PdfParser
    parser = PdfParser("0.2.0")
    pdf_bytes = FIXTURE.read_bytes()
    artifact = parser.parse(document_version_id="docv_1", pdf_bytes=pdf_bytes)
    assert artifact.parser_name == "pdf"
    assert len(artifact.blocks) > 0
    full_text = " ".join(b.text for b in artifact.blocks)
    assert "Invoice" in full_text or "21.65" in full_text


def test_real_pdf_parser_attaches_bboxes():
    from evidence_extraction_pipeline.parsing import PdfParser
    parser = PdfParser("0.2.0")
    pdf_bytes = FIXTURE.read_bytes()
    artifact = parser.parse(document_version_id="docv_1", pdf_bytes=pdf_bytes)
    blocks_with_bbox = [b for b in artifact.blocks if b.bbox is not None]
    assert len(blocks_with_bbox) > 0
    for b in blocks_with_bbox:
        assert b.bbox.x0 >= 0
        assert b.bbox.y0 >= 0
        assert b.bbox.x1 > b.bbox.x0
        assert b.bbox.y1 > b.bbox.y0


def test_real_pdf_parser_page_count():
    from evidence_extraction_pipeline.parsing import PdfParser
    parser = PdfParser("0.2.0")
    pdf_bytes = FIXTURE.read_bytes()
    artifact = parser.parse(document_version_id="docv_1", pdf_bytes=pdf_bytes)
    assert artifact.page_count >= 1


def test_real_pdf_parser_quality_metadata():
    from evidence_extraction_pipeline.parsing import PdfParser
    parser = PdfParser("0.2.0")
    pdf_bytes = FIXTURE.read_bytes()
    artifact = parser.parse(document_version_id="docv_1", pdf_bytes=pdf_bytes)
    assert artifact.quality.get("source") == "pdf_text_layer"
