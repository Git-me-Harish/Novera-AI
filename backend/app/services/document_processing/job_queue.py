"""Durable document-processing queue backed by Redis Streams.

The API process only enqueues jobs. Processing is performed by a separate
worker so uploads cannot be lost when an API worker restarts or is redeployed.

Each organization has its own stream, and the set of organizations with work
waiting is kept beside them. The worker takes one job from each waiting
organization in turn, so an organization that uploads two hundred files does
not hold another organization's single upload behind all of them.

The shared stream ``STREAM_KEY`` held every job before that; the worker still
drains it, so jobs queued before an upgrade are not lost. Nothing new is
written to it except retries of those old jobs.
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
ORGANIZATION_STREAM_PREFIX = "novera:document-processing:org:"
ACTIVE_ORGANIZATIONS_KEY = "novera:document-processing:active"
_MAXLEN = 100_000


def organization_stream(organization_id: Any) -> str:
    return f"{ORGANIZATION_STREAM_PREFIX}{organization_id}"


async def add_job(client: Any, fields: dict[str, str]) -> str:
    """Put a job on its organization's stream and mark the organization waiting.

    Both in one transaction, so the worker can never see the stream empty
    and retire the organization between them. A job that names no
    organization (queued before jobs did) goes back to the shared stream.
    """
    organization_id = fields.get("organization_id")
    if not organization_id:
        return str(await client.xadd(STREAM_KEY, fields, maxlen=_MAXLEN, approximate=True))
    pipe = client.pipeline(transaction=True)
    pipe.xadd(organization_stream(organization_id), fields, maxlen=_MAXLEN, approximate=True)
    pipe.sadd(ACTIVE_ORGANIZATIONS_KEY, organization_id)
    message_id, _ = await pipe.execute()
    return str(message_id)


class DocumentJobQueue:
    async def _client(self) -> Any:
        if not redis_manager.is_redis_active or redis_manager._client is None:
            raise RuntimeError("Durable document queue requires an available Redis connection")
        return redis_manager._client

    async def enqueue(self, document_id: UUID, *, organization_id: UUID,
                      operation: str = "process") -> str:
        """Queue a document job. The job names its organization; the worker
        checks it against the document's row before doing any work."""
        if operation not in {"process", "reprocess"}:
            raise ValueError(f"Unsupported document operation: {operation}")
        if not organization_id:
            raise ValueError("A document job always names its organization")
        client = await self._client()
        message_id = await add_job(client, {
            "document_id": str(document_id), "organization_id": str(organization_id),
            "operation": operation, "attempt": "0",
        })
        logger.info("Document job enqueued: {} ({})", document_id, operation)
        return message_id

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
        # Everything on the organization's own stream is its own.
        own = organization_stream(org)
        found[own] = []
        start = "-"
        while True:
            batch = await client.xrange(own, min=start, max="+", count=1000)
            found[own] += [message_id for message_id, _ in batch]
            if len(batch) < 1000:
                break
            start = f"({batch[-1][0]}"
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
        own = organization_stream(organization_id)
        removed += len(found[own])
        await client.delete(own)
        await client.srem(ACTIVE_ORGANIZATIONS_KEY, str(organization_id))
        return removed

    async def depth(self) -> dict[str, int]:
        """Jobs waiting or in progress, for the health check."""
        client = await self._client()
        organizations = await client.smembers(ACTIVE_ORGANIZATIONS_KEY)
        queued = 0
        for organization_id in organizations:
            queued += await client.xlen(organization_stream(organization_id))
        return {"organizations_waiting": len(organizations), "organization_jobs": queued}


document_job_queue = DocumentJobQueue()

__all__ = [
    "ACTIVE_ORGANIZATIONS_KEY",
    "ORGANIZATION_STREAM_PREFIX",
    "add_job",
    "organization_stream",
    "STREAM_KEY",
    "CONSUMER_GROUP",
    "RETRY_ZSET_KEY",
    "DEAD_LETTER_STREAM_KEY",
    "METRICS_PREFIX",
    "DocumentJobQueue",
    "document_job_queue",
]
