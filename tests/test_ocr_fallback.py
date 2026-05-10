"""Slice 53: OCR fallback via pytesseract when text layer is empty."""
import shutil
from pathlib import Path
import pytest

SCANNED_FIXTURE = Path(__file__).parent / "fixtures" / "scanned.pdf"

pytesseract = pytest.importorskip("pytesseract")
tesseract_available = shutil.which("tesseract") is not None


def test_ocr_parser_class_exists():
    from evidence_extraction_pipeline.parsing import OcrParser
    assert OcrParser is not None


def test_pdf_parser_sets_ocr_used_false_for_text_pdf():
    from evidence_extraction_pipeline.parsing import PdfParser
    from pathlib import Path
    born_digital = Path(__file__).parent / "fixtures" / "born_digital.pdf"
    parser = PdfParser("0.2.0")
    artifact = parser.parse(document_version_id="docv_1", pdf_bytes=born_digital.read_bytes())
    assert artifact.ocr_used is False


@pytest.mark.skipif(not tesseract_available, reason="tesseract binary not available")
def test_ocr_fallback_activated_for_image_only_pdf():
    from evidence_extraction_pipeline.parsing import PdfParser
    parser = PdfParser("0.2.0")
    pdf_bytes = SCANNED_FIXTURE.read_bytes()
    artifact = parser.parse(document_version_id="docv_1", pdf_bytes=pdf_bytes)
    assert artifact.ocr_used is True


def test_ocr_parser_returns_parse_artifact():
    from evidence_extraction_pipeline.parsing import OcrParser
    parser = OcrParser("0.1.0")
    # OcrParser.parse accepts pdf_bytes and returns ParseArtifact
    pdf_bytes = SCANNED_FIXTURE.read_bytes()
    # Without tesseract, it should return an artifact with empty blocks
    artifact = parser.parse(document_version_id="docv_1", pdf_bytes=pdf_bytes)
    assert artifact.document_version_id == "docv_1"
    assert artifact.parser_name == "ocr"
    assert artifact.ocr_used is True
