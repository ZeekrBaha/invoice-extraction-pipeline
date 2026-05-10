"""PDF/OCR parsing — bbox and layout artifact tests."""
from pathlib import Path
from evidence_extraction_pipeline.parsing import BoundingBox, PdfParser, TextParser

_BORN_DIGITAL = Path(__file__).parent / "fixtures" / "born_digital.pdf"


def test_text_parser_includes_reading_order():
    parser = TextParser("0.1.0")
    artifact = parser.parse(document_version_id="doc-1", text="Block one\n\nBlock two")
    assert artifact.blocks[0].reading_order == 1
    assert artifact.blocks[1].reading_order == 2


def test_text_parser_quality_metadata():
    parser = TextParser("0.1.0")
    artifact = parser.parse(document_version_id="doc-1", text="Hello world\n\nSecond block")
    assert "text_length" in artifact.quality
    assert artifact.quality["block_count"] == 2


def test_pdf_parser_attaches_bboxes():
    parser = PdfParser("0.1.0")
    content = _BORN_DIGITAL.read_bytes()
    artifact = parser.parse(document_version_id="doc-pdf-1", pdf_bytes=content)
    assert artifact.parser_name == "pdf"
    for block in artifact.blocks:
        assert isinstance(block.bbox, BoundingBox)
        assert block.bbox.x1 > block.bbox.x0


def test_pdf_parser_quality_includes_source():
    parser = PdfParser("0.1.0")
    artifact = parser.parse(document_version_id="doc-pdf-2", pdf_bytes=_BORN_DIGITAL.read_bytes())
    assert artifact.quality.get("source") == "pdf_text_layer"


def test_bounding_box_fields():
    bbox = BoundingBox(x0=10.0, y0=20.0, x1=200.0, y1=35.0)
    assert bbox.x1 - bbox.x0 == 190.0
