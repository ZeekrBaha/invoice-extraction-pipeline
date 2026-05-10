from evidence_extraction_pipeline.parsing import TextParser


def test_text_parser_creates_versioned_page_blocks_with_stable_ids() -> None:
    parser = TextParser(parser_version="0.1.0")

    artifact = parser.parse(
        document_version_id="docv_123",
        text="Invoice INV-1001\nTotal Due $21.65\n\nThank you",
    )

    assert artifact.document_version_id == "docv_123"
    assert artifact.parser_name == "text"
    assert artifact.parser_version == "0.1.0"
    assert artifact.page_count == 1
    assert artifact.ocr_used is False
    assert [block.block_id for block in artifact.blocks] == ["p1-b1", "p1-b2"]
    assert artifact.blocks[0].page_number == 1
    assert artifact.blocks[0].text == "Invoice INV-1001\nTotal Due $21.65"
    assert artifact.blocks[0].char_start == 0
    assert artifact.blocks[0].char_end == len("Invoice INV-1001\nTotal Due $21.65")
    assert artifact.blocks[1].text == "Thank you"
