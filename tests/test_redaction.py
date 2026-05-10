from evidence_extraction_pipeline.security import redact_for_logging


def test_redact_for_logging_masks_email_and_phone_values() -> None:
    payload = {
        "reviewer_email": "reviewer@example.com",
        "phone": "+1 (555) 123-4567",
        "status": "queued_for_review",
    }

    redacted = redact_for_logging(payload)

    assert redacted == {
        "reviewer_email": "[REDACTED_EMAIL]",
        "phone": "[REDACTED_PHONE]",
        "status": "queued_for_review",
    }


def test_redact_for_logging_removes_raw_document_text_fields() -> None:
    payload = {
        "document_id": "doc_123",
        "raw_text": "Invoice includes baha@example.com and +1 555 123 4567",
        "prompt": "Extract invoice total from raw document.",
        "model_response": "Total is $21.65",
    }

    redacted = redact_for_logging(payload)

    assert redacted == {
        "document_id": "doc_123",
        "raw_text": "[REDACTED_DOCUMENT_TEXT]",
        "prompt": "[REDACTED_DOCUMENT_TEXT]",
        "model_response": "[REDACTED_DOCUMENT_TEXT]",
    }


def test_redact_for_logging_handles_nested_payloads() -> None:
    payload = {
        "event": "correction_created",
        "actor": {"email": "reviewer@example.com"},
        "source": {"quote": "Email reviewer@example.com"},
    }

    redacted = redact_for_logging(payload)

    assert redacted["actor"]["email"] == "[REDACTED_EMAIL]"
    assert redacted["source"]["quote"] == "Email [REDACTED_EMAIL]"
