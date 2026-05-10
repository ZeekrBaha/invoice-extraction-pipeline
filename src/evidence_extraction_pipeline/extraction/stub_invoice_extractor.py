import re

from evidence_extraction_pipeline.parsing import ParseArtifact, TextBlock
from evidence_extraction_pipeline.provenance import Confidence, ExtractedField, FieldSource, ModelMetadata
from evidence_extraction_pipeline.retrieval import TrustedPatchRetriever
from evidence_extraction_pipeline.routing import route_invoice_total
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
        total = _find_money_after_label(text, "Total Due")
        total_match = _find_money_match_after_label(text, "Total Due")
        if subtotal is None or tax is None or total is None or total_match is None:
            return []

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
        confidence = Confidence(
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
        return [
            route_invoice_total(
                raw_value=f"${total:.2f}",
                amount=total,
                currency="USD",
                subtotal=subtotal,
                tax=tax,
                source=source,
                model=model,
                confidence=confidence,
            )
        ]


def _find_money_after_label(text: str, label: str) -> float | None:
    match = _find_money_match_after_label(text, label)
    if match is None:
        return None
    amount_text = match.group("amount").replace(",", "")
    return float(amount_text)


def _find_money_match_after_label(text: str, label: str) -> re.Match[str] | None:
    return re.search(
        rf"{re.escape(label)}\s+\$(?P<amount>\d[\d,]*(?:\.\d+)?)",
        text,
        flags=re.IGNORECASE,
    )


def _block_containing(blocks: list[TextBlock], text: str) -> TextBlock | None:
    for block in blocks:
        if text in block.text:
            return block
    return None
