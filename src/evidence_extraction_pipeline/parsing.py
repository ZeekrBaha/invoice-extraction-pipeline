from dataclasses import dataclass, field


@dataclass(frozen=True)
class BoundingBox:
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass(frozen=True)
class TableCell:
    row: int
    col: int
    text: str
    bbox: BoundingBox | None = None


@dataclass(frozen=True)
class TextBlock:
    block_id: str
    page_number: int
    text: str
    char_start: int
    char_end: int
    bbox: BoundingBox | None = None
    ocr_confidence: float | None = None
    reading_order: int | None = None


@dataclass(frozen=True)
class ParseArtifact:
    document_version_id: str
    parser_name: str
    parser_version: str
    page_count: int
    ocr_used: bool
    blocks: list[TextBlock]
    tables: list[list[TableCell]] = field(default_factory=list)
    quality: dict = field(default_factory=dict)


class TextParser:
    parser_name = "text"

    def __init__(self, parser_version: str):
        self.parser_version = parser_version

    def parse(self, *, document_version_id: str, text: str) -> ParseArtifact:
        blocks: list[TextBlock] = []
        search_from = 0
        for block_number, raw_block in enumerate(text.split("\n\n"), start=1):
            block_text = raw_block.strip()
            if not block_text:
                continue
            char_start = text.index(block_text, search_from)
            char_end = char_start + len(block_text)
            search_from = char_end
            blocks.append(
                TextBlock(
                    block_id=f"p1-b{block_number}",
                    page_number=1,
                    text=block_text,
                    char_start=char_start,
                    char_end=char_end,
                    reading_order=block_number,
                )
            )

        return ParseArtifact(
            document_version_id=document_version_id,
            parser_name=self.parser_name,
            parser_version=self.parser_version,
            page_count=1,
            ocr_used=False,
            blocks=blocks,
            quality={"text_length": len(text), "block_count": len(blocks)},
        )


class PdfParser:
    """PDF parser using PyMuPDF for real bbox extraction.

    Falls back to OcrParser when a page has no text layer (scanned PDF).
    """

    parser_name = "pdf"

    def __init__(self, parser_version: str):
        self.parser_version = parser_version

    def parse(self, *, document_version_id: str, pdf_bytes: bytes) -> ParseArtifact:
        import fitz  # PyMuPDF

        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        blocks: list[TextBlock] = []
        page_count = doc.page_count
        has_text = False
        block_number = 0

        for page_idx in range(page_count):
            page = doc[page_idx]
            page_number = page_idx + 1
            char_cursor = 0

            for block in page.get_text("blocks"):
                # block: (x0, y0, x1, y1, text, block_no, block_type)
                x0, y0, x1, y1, text, _bno, btype = block
                if btype != 0:  # skip image blocks
                    continue
                text = text.strip()
                if not text:
                    continue
                has_text = True
                block_number += 1
                bbox = BoundingBox(x0=x0, y0=y0, x1=x1, y1=y1)
                blocks.append(
                    TextBlock(
                        block_id=f"p{page_number}-b{block_number}",
                        page_number=page_number,
                        text=text,
                        char_start=char_cursor,
                        char_end=char_cursor + len(text),
                        bbox=bbox,
                        ocr_confidence=None,
                        reading_order=block_number,
                    )
                )
                char_cursor += len(text) + 1

        doc.close()

        # If no text layer found, fall back to OCR
        if not has_text:
            return OcrParser(self.parser_version).parse(
                document_version_id=document_version_id,
                pdf_bytes=pdf_bytes,
            )

        return ParseArtifact(
            document_version_id=document_version_id,
            parser_name=self.parser_name,
            parser_version=self.parser_version,
            page_count=page_count,
            ocr_used=False,
            blocks=blocks,
            tables=[],
            quality={"source": "pdf_text_layer", "block_count": len(blocks)},
        )


class OcrParser:
    """OCR-based parser for scanned PDFs with no text layer.

    Uses pytesseract if available; returns empty blocks gracefully when
    the tesseract binary is not installed (CI without system dependency).
    """

    parser_name = "ocr"

    def __init__(self, parser_version: str):
        self.parser_version = parser_version

    def parse(self, *, document_version_id: str, pdf_bytes: bytes) -> ParseArtifact:
        import fitz

        try:
            import pytesseract
            from PIL import Image
            import io
            tesseract_available = True
        except ImportError:
            tesseract_available = False

        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        page_count = doc.page_count
        blocks: list[TextBlock] = []
        block_number = 0
        char_cursor = 0

        for page_idx in range(page_count):
            page = doc[page_idx]
            page_number = page_idx + 1
            if not tesseract_available:
                continue

            try:
                pix = page.get_pixmap(dpi=150)
                img_bytes = pix.tobytes("png")
                image = Image.open(io.BytesIO(img_bytes))
                ocr_data = pytesseract.image_to_data(
                    image, output_type=pytesseract.Output.DICT
                )
                for i, word in enumerate(ocr_data["text"]):
                    word = word.strip()
                    if not word:
                        continue
                    conf = ocr_data["conf"][i]
                    conf_float = float(conf) / 100.0 if conf != -1 else None
                    block_number += 1
                    x, y, w, h = (
                        ocr_data["left"][i],
                        ocr_data["top"][i],
                        ocr_data["width"][i],
                        ocr_data["height"][i],
                    )
                    blocks.append(
                        TextBlock(
                            block_id=f"p{page_number}-b{block_number}",
                            page_number=page_number,
                            text=word,
                            char_start=char_cursor,
                            char_end=char_cursor + len(word),
                            bbox=BoundingBox(
                                x0=float(x), y0=float(y),
                                x1=float(x + w), y1=float(y + h),
                            ),
                            ocr_confidence=conf_float,
                            reading_order=block_number,
                        )
                    )
                    char_cursor += len(word) + 1
            except Exception:
                pass

        doc.close()
        return ParseArtifact(
            document_version_id=document_version_id,
            parser_name=self.parser_name,
            parser_version=self.parser_version,
            page_count=page_count,
            ocr_used=True,
            blocks=blocks,
            tables=[],
            quality={"source": "ocr", "block_count": len(blocks)},
        )
