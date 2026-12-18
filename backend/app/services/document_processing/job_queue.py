"""Durable document-processing queue backed by Redis Streams.

The API process only enqueues jobs. Processing is performed by a separate
worker so uploads cannot be lost when an API worker restarts or is redeployed.
"""
from __future__ import annotations

import json
from typing import Any, Iterable
from uuid import UUID

from loguru import logger

from app.core.redis_manager import redis_manager


STREAM_KEY = "novera:document-processing"
CONSUMER_GROUP = "document-processors"
RETRY_ZSET_KEY = "novera:document-processing:retries"
DEAD_LETTER_STREAM_KEY = "novera:document-processing:dead-letter"
METRICS_PREFIX = "novera:document-processing:metrics:"


class DocumentJobQueue:
    async def _client_and_group(self) -> Any:
        if not redis_manager.is_redis_active or redis_manager._client is None:
            raise RuntimeError("Durable document queue requires an available Redis connection")

        client = redis_manager._client
        try:
            await client.xgroup_create(
                name=STREAM_KEY,
                groupname=CONSUMER_GROUP,
                id="0",
                mkstream=True,
            )
        except Exception as exc:
            if "BUSYGROUP" not in str(exc):
                raise
        return client

    async def enqueue(self, document_id: UUID, *, organization_id: UUID,
                      operation: str = "process") -> str:
        """Queue a document job. The job names its organization; the worker
        checks it against the document's row before doing any work."""
        if operation not in {"process", "reprocess"}:
            raise ValueError(f"Unsupported document operation: {operation}")
        if not organization_id:
            raise ValueError("A document job always names its organization")
        client = await self._client_and_group()
        message_id = await client.xadd(
            STREAM_KEY,
            {"document_id": str(document_id), "organization_id": str(organization_id),
             "operation": operation, "attempt": "0"},
            maxlen=100_000,
            approximate=True,
        )
        logger.info("Document job enqueued: {} ({})", document_id, operation)
        return str(message_id)

    async def _jobs_of(self, client: Any, organization_id: Any,
                       document_ids: Iterable[Any]) -> dict[str, list[str]]:
        """Every queued, dead-lettered or retrying job of an organization.

        Jobs from before 6g.1 carry no organization, so a job also counts
        when it names one of the organization's documents.
        """
        org, docs = str(organization_id), {str(d) for d in document_ids}

        def ours(fields: dict) -> bool:
            return fields.get("organization_id") == org or fields.get("document_id") in docs

        found: dict[str, list[str]] = {STREAM_KEY: [], DEAD_LETTER_STREAM_KEY: [], RETRY_ZSET_KEY: []}
        for stream in (STREAM_KEY, DEAD_LETTER_STREAM_KEY):
            start = "-"
            while True:
                batch = await client.xrange(stream, min=start, max="+", count=1000)
                found[stream] += [message_id for message_id, fields in batch if ours(fields)]
                if len(batch) < 1000:
                    break
                start = f"({batch[-1][0]}"
        for raw in await client.zrange(RETRY_ZSET_KEY, 0, -1):
            try:
                if ours(json.loads(raw)):
                    found[RETRY_ZSET_KEY].append(raw)
            except (TypeError, ValueError):
                continue
        return found

    async def count_organization_jobs(self, organization_id: Any, document_ids: Iterable[Any] = ()) -> int:
        if not redis_manager.is_redis_active or redis_manager._client is None:
            return 0
        found = await self._jobs_of(redis_manager._client, organization_id, document_ids)
        return sum(len(ids) for ids in found.values())

    async def purge_organization(self, organization_id: Any, document_ids: Iterable[Any] = ()) -> int:
        """Remove every job of a deleted organization; returns how many."""
        if not redis_manager.is_redis_active or redis_manager._client is None:
            return 0
        client = redis_manager._client
        found = await self._jobs_of(client, organization_id, document_ids)
        removed = 0
        if found[STREAM_KEY]:
            try:
                await client.xack(STREAM_KEY, CONSUMER_GROUP, *found[STREAM_KEY])
            except Exception:
                pass  # no consumer group yet: nothing was ever delivered
            removed += await client.xdel(STREAM_KEY, *found[STREAM_KEY])
        if found[DEAD_LETTER_STREAM_KEY]:
            removed += await client.xdel(DEAD_LETTER_STREAM_KEY, *found[DEAD_LETTER_STREAM_KEY])
        if found[RETRY_ZSET_KEY]:
            removed += await client.zrem(RETRY_ZSET_KEY, *found[RETRY_ZSET_KEY])
        return removed


document_job_queue = DocumentJobQueue()

__all__ = [
    "STREAM_KEY",
    "CONSUMER_GROUP",
    "RETRY_ZSET_KEY",
    "DEAD_LETTER_STREAM_KEY",
    "METRICS_PREFIX",
    "DocumentJobQueue",
    "document_job_queue",
]
