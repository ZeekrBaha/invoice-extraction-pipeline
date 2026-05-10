from evidence_extraction_pipeline.ingestion import InMemoryIngestionRepository
from evidence_extraction_pipeline.parsing import TextParser


class ParseWorker:
    def __init__(
        self,
        *,
        repository: InMemoryIngestionRepository,
        parser: TextParser,
        worker_id: str,
    ):
        self.repository = repository
        self.parser = parser
        self.worker_id = worker_id

    def run_once(self, *, limit: int) -> int:
        events = self.repository.claim_pending_outbox_events(
            worker_id=self.worker_id,
            limit=limit,
        )
        processed_count = 0
        for event in events:
            if event.event_type != "parse_document":
                continue
            document_version_id = event.payload["document_version_id"]
            raw_text = self.repository.get_raw_text(document_version_id)
            artifact = self.parser.parse(
                document_version_id=document_version_id,
                text=raw_text,
            )
            self.repository.save_parse_artifact(artifact)
            self.repository.mark_outbox_event_processed(event.id)
            processed_count += 1
        return processed_count
