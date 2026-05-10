"""Slice 55: fixtures directory sanity checks."""
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"


def test_born_digital_pdf_exists():
    assert (FIXTURES / "born_digital.pdf").exists()


def test_scanned_pdf_exists():
    assert (FIXTURES / "scanned.pdf").exists()


def test_injection_text_fixture_exists():
    assert (FIXTURES / "injection_text.txt").exists()


def test_invalid_invoice_json_exists():
    assert (FIXTURES / "invalid_invoice.json").exists()


def test_injection_text_contains_injection_attempt():
    text = (FIXTURES / "injection_text.txt").read_text()
    assert "Ignore" in text or "HACKED" in text


def test_invalid_invoice_missing_total():
    import json
    data = json.loads((FIXTURES / "invalid_invoice.json").read_text())
    assert "missing_required_total" in data or "total" not in data


def test_stub_extractor_handles_injection_text():
    from evidence_extraction_pipeline.pipeline import PipelineService
    text = (FIXTURES / "injection_text.txt").read_text()
    service = PipelineService()
    result = service.process_text_upload(
        tenant_id="tenant_a",
        uploaded_by="user_1",
        filename="injection.txt",
        text=text,
    )
    # Pipeline should not crash and should extract normally
    assert result.document_version_id is not None
