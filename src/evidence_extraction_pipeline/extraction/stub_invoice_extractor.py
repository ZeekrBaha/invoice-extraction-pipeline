import re

from evidence_extraction_pipeline.parsing import ParseArtifact, TextBlock
from evidence_extraction_pipeline.provenance import Confidence, ExtractedField, FieldSource, ModelMetadata
from evidence_extraction_pipeline.retrieval import TrustedPatchRetriever
from evidence_extraction_pipeline.routing import route_generic_field, route_invoice_total
from evidence_extraction_pipeline.security import detect_prompt_injection


class StubInvoiceExtractor:
    def __init__(
        self,
        *,
        extract_model: str,
        prompt_hash: str,
        trusted_patch_retriever: TrustedPatchRetriever | None = None,
    ):
        self.extract_model = extract_model
        self.prompt_hash = prompt_hash
        self.trusted_patch_retriever = trusted_patch_retriever

    def extract(
        self,
        *,
        document_version_id: str,
        parse_artifact: ParseArtifact | None,
    ) -> list[ExtractedField]:
        if parse_artifact is None:
            return []

        text = "\n".join(block.text for block in parse_artifact.blocks)
        prompt_injection_detected = detect_prompt_injection(text)
        subtotal = _find_money_after_label(text, "Subtotal")
        tax = _find_money_after_label(text, "Tax")
        total_match = (
            _find_money_match_after_label(text, "Total Due")
            or _find_total_match(text)
        )
        if total_match is None:
            return []
        total = _parse_amount(total_match.group("amount"))
        if total is None:
            return []
        if subtotal is None:
            subtotal = 0.0
        if tax is None:
            tax = 0.0

        source_block = _block_containing(parse_artifact.blocks, total_match.group(0))
        if source_block is None:
            return []

        quote = total_match.group(0)
        char_start = source_block.text.index(quote)
        source = FieldSource(
            document_version_id=document_version_id,
            parse_artifact_id=f"{parse_artifact.parser_name}:{parse_artifact.parser_version}",
            page_number=source_block.page_number,
            block_id=source_block.block_id,
            char_start=source_block.char_start + char_start,
            char_end=source_block.char_start + char_start + len(quote),
            quote=quote,
            bbox=source_block.bbox,
        )
        trusted_patches = (
            self.trusted_patch_retriever.for_field_path("invoice.total")
            if self.trusted_patch_retriever is not None
            else []
        )
        model = ModelMetadata(
            extract_model=self.extract_model,
            verify_model=None,
            prompt_hash=self.prompt_hash,
            few_shot_ids=[patch.correction_event_id for patch in trusted_patches],
            provider="stub",
        )
        total_confidence = Confidence(
            raw=0.9,
            calibrated=0.9,
            features={
                "extractor": "deterministic_stub",
                "citation_present": True,
                "trusted_patch_count": len(trusted_patches),
                "prompt_injection_detected": prompt_injection_detected,
                "document_text_treated_as_data": True,
            },
        )
        fields: list[ExtractedField] = [
            route_invoice_total(
                raw_value=f"${total:.2f}",
                amount=total,
                currency="USD",
                subtotal=subtotal,
                tax=tax,
                source=source,
                model=model,
                confidence=total_confidence,
            )
        ]

        vendor = _find_after_label(text, "Vendor")
        invoice_number = _find_after_label(text, "Invoice")
        issue_date = _find_date_after_label(text, "Date")
        due_date = _find_date_after_label(text, "Due")

        for field_path, value, required in [
            ("invoice.vendor", vendor, True),
            ("invoice.invoice_number", invoice_number, True),
            ("invoice.issue_date", issue_date, True),
            ("invoice.due_date", due_date, False),
        ]:
            if value is None:
                continue
            value_block = _block_containing(parse_artifact.blocks, value)
            field_source = None
            if value_block is not None:
                cs = value_block.text.index(value)
                field_source = FieldSource(
                    document_version_id=document_version_id,
                    parse_artifact_id=f"{parse_artifact.parser_name}:{parse_artifact.parser_version}",
                    page_number=value_block.page_number,
                    block_id=value_block.block_id,
                    char_start=value_block.char_start + cs,
                    char_end=value_block.char_start + cs + len(value),
                    quote=value,
                    bbox=value_block.bbox,
                )
            fields.append(
                route_generic_field(
                    field_path=field_path,
                    raw_value=value,
                    normalized_value=value,
                    source=field_source,
                    model=model,
                    confidence=Confidence(
                        raw=0.85 if field_source else 0.4,
                        calibrated=0.85 if field_source else 0.4,
                        features={
                            "extractor": "deterministic_stub",
                            "citation_present": field_source is not None,
                            "prompt_injection_detected": prompt_injection_detected,
                        },
                    ),
                    required=required,
                )
            )

        return fields


def _find_money_after_label(text: str, label: str) -> float | None:
    match = _find_money_match_after_label(text, label)
    if match is None:
        return None
    return _parse_amount(match.group("amount"))


def _parse_amount(amount_text: str) -> float | None:
    cleaned = amount_text.replace(",", "").replace(" ", "")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _find_money_match_after_label(text: str, label: str) -> re.Match[str] | None:
    return re.search(
        rf"{re.escape(label)}\s+\$(?P<amount>\d[\d,]*(?:\.\d+)?)",
        text,
        flags=re.IGNORECASE,
    )


def _find_total_match(text: str) -> re.Match[str] | None:
    m = re.search(
        r"TOTAL\s+\$?\s*(?P<amount>\d[\d,]*(?:\.\d+)?)",
        text,
        flags=re.IGNORECASE,
    )
    if m:
        return m
    m = re.search(
        r"TOTAL\s+.*?\n\s*\$?\s*(?P<amount>\d[\d,]*(?:\.\d+)?)",
        text,
        flags=re.IGNORECASE,
    )
    return m


def _find_after_label(text: str, label: str) -> str | None:
    match = re.search(rf"{re.escape(label)}\s+(?P<value>\S+)", text, flags=re.IGNORECASE)
    if match is None:
        return None
    return match.group("value").rstrip(",;:")


def _find_date_after_label(text: str, label: str) -> str | None:
    label_pattern = r"Date|Issue\s+Date" if label.lower() == "date" else r"Due|Due\s+Date"
    match = re.search(
        rf"^\s*(?:{label_pattern})\s+(?P<value>\d{{4}}-\d{{2}}-\d{{2}})\b",
        text,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    if match is None:
        return None
    return match.group("value")


def _block_containing(blocks: list[TextBlock], text: str) -> TextBlock | None:
    for block in blocks:
        if text in block.text:
            return block
    return None
