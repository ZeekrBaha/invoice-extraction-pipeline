from evidence_extraction_pipeline.ingestion import InMemoryIngestionRepository
from evidence_extraction_pipeline.parsing import PdfParser, TextParser


class ParseWorker:
    def __init__(
        self,
        *,
        repository: InMemoryIngestionRepository,
        parser: TextParser,
        pdf_parser: PdfParser | None = None,
        worker_id: str,
    ):
        self.repository = repository
        self.parser = parser
        self.pdf_parser = pdf_parser or PdfParser(parser.parser_version)
        self.worker_id = worker_id

    def run_once(self, *, limit: int) -> int:
        """Claim and handle up to limit events, returning the forward-progress count."""
        events = self.repository.claim_pending_outbox_events(
            worker_id=self.worker_id,
            limit=limit,
        )
        handled_count = 0
        for event in events:
            if event.event_type != "parse_document":
                self.repository.mark_outbox_event_failed(
                    event.id,
                    f"unsupported event type: {event.event_type}",
                )
                handled_count += 1
                continue
            _set_repository_tenant_context(self.repository, event.tenant_id)
            try:
                document_version_id = event.payload.get("document_version_id")
                if not document_version_id:
                    raise ValueError("missing document_version_id in event payload")
                document_version = self.repository.get_document_version_by_id(document_version_id)
                if document_version is None:
                    raise ValueError(f"document version not found: {document_version_id}")
                if _is_pdf(document_version.content_type, document_version.filename):
                    artifact = self.pdf_parser.parse(
                        document_version_id=document_version_id,
                        pdf_bytes=self.repository.get_raw_bytes(document_version_id),
                    )
                else:
                    raw_text = self.repository.get_raw_text(document_version_id)
                    artifact = self.parser.parse(
                        document_version_id=document_version_id,
                        text=raw_text,
                    )
                self.repository.save_parse_artifact(artifact)
                self.repository.mark_outbox_event_processed(event.id)
                handled_count += 1
            except Exception as exc:
                self.repository.mark_outbox_event_failed(event.id, str(exc))
                handled_count += 1
        return handled_count


def _is_pdf(content_type: str, filename: str) -> bool:
    return content_type == "application/pdf" or filename.lower().endswith(".pdf")


def _set_repository_tenant_context(repository: object, tenant_id: str) -> None:
    set_tenant_context = getattr(repository, "set_tenant_context", None)
    if callable(set_tenant_context):
        set_tenant_context(tenant_id)
