"""Async worker queue dispatcher.

The dispatcher loop polls the outbox table (or in-memory store) for pending
events and dispatches them to the appropriate handler.  Postgres workers use
SELECT ... FOR UPDATE SKIP LOCKED so multiple dispatcher instances can run
safely in parallel.

Usage (standalone process)::

    import asyncio
    from evidence_extraction_pipeline.workers.queue import WorkerQueue
    from evidence_extraction_pipeline.ingestion import InMemoryIngestionRepository
    from evidence_extraction_pipeline.parsing import TextParser
    from evidence_extraction_pipeline.workers.parse_worker import ParseWorker

    repo = InMemoryIngestionRepository()
    parser = TextParser("0.1.0")
    parse_worker = ParseWorker(repository=repo, parser=parser, worker_id="w1")
    queue = WorkerQueue(repository=repo, handlers={"parse_document": parse_worker.run_once})
    asyncio.run(queue.run_forever(poll_interval=2.0))
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any, Callable

logger = logging.getLogger(__name__)


@dataclass
class WorkerQueue:
    """Dispatcher that drives outbox events to handler functions.

    Each handler is keyed by event_type and receives (limit) as its single
    argument and returns the number of events it handled, including terminal
    failures. WorkerQueue uses that count as forward progress while draining.
    """

    repository: Any
    handlers: dict[str, Callable[[int], int]] = field(default_factory=dict)
    worker_id: str = "queue_dispatcher"
    batch_size: int = 10

    def poll_once(self) -> int:
        """Call all registered handlers; each handler owns its own claim cycle.

        Handlers (e.g. ParseWorker.run_once) are responsible for claiming
        outbox events via SELECT ... FOR UPDATE SKIP LOCKED so multiple
        WorkerQueue instances can run in parallel safely.
        WorkerQueue's role is only to schedule when handlers are called.
        """
        processed = 0
        for event_type, handler in self.handlers.items():
            try:
                n = handler(limit=self.batch_size)
                if isinstance(n, int):
                    processed += n
            except Exception:
                logger.exception("Handler failed for event_type=%s", event_type)
        return processed

    async def run_forever(self, poll_interval: float = 2.0) -> None:
        """Run the dispatcher loop indefinitely (for use as a background task)."""
        logger.info("WorkerQueue starting (poll_interval=%.1fs)", poll_interval)
        while True:
            try:
                count = self.poll_once()
                if count:
                    logger.debug("Processed %d events", count)
            except Exception:
                logger.exception("WorkerQueue poll error")
            await asyncio.sleep(poll_interval)

    def run_sync(self, *, max_events: int = 100) -> int:
        """Process up to max_events synchronously; useful for tests and CLI scripts."""
        total = 0
        while total < max_events:
            n = self.poll_once()
            if n == 0:
                break
            total += n
        return total
