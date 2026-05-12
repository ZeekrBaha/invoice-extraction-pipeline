"""Async worker queue dispatcher tests."""
from datetime import UTC, datetime

from evidence_extraction_pipeline.ingestion import (
    InMemoryIngestionRepository,
    IngestionService,
    OutboxEvent,
)
from evidence_extraction_pipeline.parsing import TextParser
from evidence_extraction_pipeline.workers.parse_worker import ParseWorker
from evidence_extraction_pipeline.workers.queue import WorkerQueue


def _make_repo_with_upload(text: str = "Invoice Total: $100.00") -> tuple:
    repo = InMemoryIngestionRepository()
    svc = IngestionService(repo)
    result = svc.ingest_upload(
        tenant_id="tenant-q",
        uploaded_by="user-1",
        filename="inv.txt",
        content_type="text/plain",
        raw_bytes=text.encode(),
    )
    return repo, result.document_version_id


def test_queue_processes_pending_outbox_event():
    repo, doc_id = _make_repo_with_upload()
    assert repo.outbox_event_count() == 1

    parser = TextParser("0.1.0")
    parse_worker = ParseWorker(repository=repo, parser=parser, worker_id="w1")
    queue = WorkerQueue(
        repository=repo,
        handlers={"parse_document": parse_worker.run_once},
    )

    count = queue.poll_once()
    assert count == 1
    # Event should now be processed
    assert all(e.status == "processed" for e in repo.outbox_events)


def test_queue_does_not_double_process():
    repo, _ = _make_repo_with_upload()
    parser = TextParser("0.1.0")
    parse_worker = ParseWorker(repository=repo, parser=parser, worker_id="w1")
    queue = WorkerQueue(
        repository=repo,
        handlers={"parse_document": parse_worker.run_once},
    )
    first = queue.poll_once()
    second = queue.poll_once()
    assert first == 1
    assert second == 0  # already processed


def test_queue_run_sync_processes_all():
    repo = InMemoryIngestionRepository()
    svc = IngestionService(repo)
    for i in range(3):
        svc.ingest_upload(
            tenant_id="tenant-q",
            uploaded_by="user-1",
            filename=f"inv{i}.txt",
            content_type="text/plain",
            raw_bytes=f"Invoice {i}".encode(),
        )
    parser = TextParser("0.1.0")
    parse_worker = ParseWorker(repository=repo, parser=parser, worker_id="w1")
    queue = WorkerQueue(
        repository=repo,
        handlers={"parse_document": parse_worker.run_once},
    )
    total = queue.run_sync(max_events=10)
    assert total == 3


def test_queue_run_sync_continues_after_terminal_failure():
    repo, _ = _make_repo_with_upload()
    repo.outbox_events.insert(
        0,
        OutboxEvent(
            id="bad-event",
            tenant_id="tenant-q",
            event_type="parse_document",
            aggregate_id="bad",
            idempotency_key="parse_document:bad",
            payload={},
            created_at=datetime.now(UTC),
        ),
    )
    parser = TextParser("0.1.0")
    parse_worker = ParseWorker(repository=repo, parser=parser, worker_id="w1")
    queue = WorkerQueue(
        repository=repo,
        handlers={"parse_document": parse_worker.run_once},
        batch_size=1,
    )

    total = queue.run_sync(max_events=10)

    assert total == 2
    assert repo.outbox_events[0].status == "failed"
    assert repo.outbox_events[1].status == "processed"
