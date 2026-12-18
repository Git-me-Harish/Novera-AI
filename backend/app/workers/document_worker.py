"""Redis Streams worker for document extraction, chunking and embedding.

Organizations take turns: each round takes at most one job from every
organization with work waiting (see job_queue), then one from the shared
stream that holds jobs queued before per-organization streams existed.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from uuid import UUID

import redis.asyncio as aioredis
from loguru import logger
from sqlalchemy import select, update

from app.core.config import settings
from app.services.document_processing.processor import user_facing_error
from app.services.document_processing.text_extractor import ExtractionError
from app.db.row_security import organization_of_document, organization_session, system_session
from app.models.document import Document
from app.models.organization import Organization
from app.services.document_processing.job_queue import (
    ACTIVE_ORGANIZATIONS_KEY,
    CONSUMER_GROUP,
    DEAD_LETTER_STREAM_KEY,
    METRICS_PREFIX,
    RETRY_ZSET_KEY,
    STREAM_KEY,
    add_job,
    organization_stream,
)
from app.services.document_processing.processor import document_processor
from app.services.tenancy import metering


CONSUMER_NAME = os.getenv("DOCUMENT_WORKER_NAME", f"worker-{os.getpid()}")
# A job left pending this long by a crashed worker is taken over.
RECLAIM_IDLE_MS = 60_000
IDLE_SLEEP_SECONDS = 1.0

# Retire an organization whose stream is empty, atomically against add_job.
# Finished jobs are deleted from organization streams, so an empty stream
# also has nothing pending.
_RETIRE = """
if redis.call('XLEN', KEYS[1]) == 0 then
  redis.call('SREM', KEYS[2], ARGV[1])
  redis.call('DEL', KEYS[1])
  return 1
end
return 0
"""


async def _ensure_group(client, stream: str = STREAM_KEY, *, create_stream: bool = True) -> None:
    try:
        await client.xgroup_create(
            name=stream,
            groupname=CONSUMER_GROUP,
            id="0",
            mkstream=create_stream,
        )
    except Exception as exc:
        if "BUSYGROUP" not in str(exc):
            raise


async def _done(client, stream: str, message_id: str) -> None:
    """Acknowledge a finished job; organization streams also drop it."""
    await client.xack(stream, CONSUMER_GROUP, message_id)
    if stream != STREAM_KEY:
        await client.xdel(stream, message_id)


async def _next_job(client, stream: str):
    """(message id, fields) of the next job on ``stream``, or None.

    A job a crashed worker left pending comes first. Organization streams
    are created by add_job without a group; the group is added on first read.
    """
    for _ in range(2):
        try:
            reclaimed = await client.xautoclaim(
                stream, CONSUMER_GROUP, CONSUMER_NAME,
                min_idle_time=RECLAIM_IDLE_MS, start_id="0-0", count=1,
            )
            if reclaimed[1]:
                return reclaimed[1][0]
            messages = await client.xreadgroup(CONSUMER_GROUP, CONSUMER_NAME, {stream: ">"}, count=1)
            for _, entries in messages or []:
                for entry in entries:
                    return entry
            return None
        except Exception as exc:
            if "NOGROUP" not in str(exc):
                raise
            try:
                await _ensure_group(client, stream, create_stream=False)
            except Exception:
                return None  # the stream was retired meanwhile: nothing to do
    return None


_last_served: str | None = None


async def _serve_round(client) -> bool:
    """One job from each organization with work waiting, in turn; True if any ran."""
    global _last_served
    waiting = sorted(await client.smembers(ACTIVE_ORGANIZATIONS_KEY))
    if not waiting:
        return False
    if _last_served in waiting:
        # Start after the organization served last, so a round cut short by
        # a long job does not favour the organizations at the front.
        at = waiting.index(_last_served) + 1
        waiting = waiting[at:] + waiting[:at]
    worked = False
    for organization_id in waiting:
        stream = organization_stream(organization_id)
        job = await _next_job(client, stream)
        if job is None:
            await client.eval(_RETIRE, 2, stream, ACTIVE_ORGANIZATIONS_KEY, organization_id)
            continue
        message_id, fields = job
        await _process_message(client, message_id, fields, stream)
        _last_served = organization_id
        worked = True
    return worked


async def _serve_shared(client) -> bool:
    """One job from the shared stream of jobs queued before the upgrade."""
    job = await _next_job(client, STREAM_KEY)
    if job is None:
        return False
    message_id, fields = job
    await _process_message(client, message_id, fields, STREAM_KEY)
    return True


SUSPENDED = "organization is suspended"
SUSPENDED_MESSAGE = "Processing stopped while the organization was suspended. Reprocess it to try again."


async def _refusal(document_id: UUID, fields: dict[str, str]) -> str | None:
    """Why this job must not run, or None when it may.

    The job's organization must match the document's row, and that
    organization must still be active. A refused job is dropped, never
    retried: no retry can make it valid, and each attempt would spend.
    Jobs queued before jobs named their organization are checked by row.
    """
    async with system_session("admit a queued document job") as db:
        row = (await db.execute(
            select(Document.organization_id, Organization.is_active)
            .join(Organization, Organization.id == Document.organization_id)
            .where(Document.id == document_id)
        )).first()
    if row is None:
        return "document or organization no longer exists"
    named = fields.get("organization_id")
    if named and named != str(row.organization_id):
        return "job names a different organization than the document"
    if not row.is_active:
        return SUSPENDED
    return None


async def _process_message(client, message_id: str, fields: dict[str, str],
                           stream: str = STREAM_KEY) -> None:
    document_id = UUID(fields["document_id"])
    operation = fields.get("operation", "process")
    logger.info("Processing document job {}: {} ({})", message_id, document_id, operation)

    refusal = await _refusal(document_id, fields)
    if refusal is not None:
        if refusal == SUSPENDED:
            # Visible to the organization's admins once it is reactivated.
            async with system_session("stop a document job of a suspended organization") as db:
                await db.execute(update(Document).where(Document.id == document_id)
                                 .values(status="failed", processing_error=SUSPENDED_MESSAGE))
                await db.commit()
        await _done(client, stream, message_id)
        await client.incr(f"{METRICS_PREFIX}dropped")
        logger.warning("Document job {} dropped: {}", message_id, refusal)
        return

    try:
        if operation == "process":
            organization_id = await organization_of_document(document_id)
            if organization_id is None:
                raise ValueError(f"Document {document_id} not found")
            async with organization_session(organization_id) as db:
                document = await db.get(Document, document_id)
                if document is None:
                    raise ValueError(f"Document {document_id} not found")
                # A worker can crash after committing and before XACK. Treat a
                # completed document as an idempotent success on redelivery.
                if document.status == "completed":
                    await _done(client, stream, message_id)
                    await client.incr(f"{METRICS_PREFIX}succeeded")
                    return
                await document_processor.process_document(
                    document_id, Path(document.file_path), db
                )
        elif operation == "reprocess":
            await document_processor.reprocess_document(document_id)
        else:
            raise ValueError(f"Unsupported document operation: {operation}")
    except Exception as exc:
        attempt = int(fields.get("attempt", "0")) + 1
        async with system_session("record a failed document job") as db:
            await db.execute(
                update(Document)
                .where(Document.id == document_id)
                .values(status="failed", processing_error=user_facing_error(exc))
            )
            await db.commit()

        await client.incr(f"{METRICS_PREFIX}failed")
        if isinstance(exc, ExtractionError):
            # The file itself is unreadable (corrupt, encrypted, scanned with
            # no OCR): retrying repeats expensive work and cannot succeed.
            await _done(client, stream, message_id)
            logger.warning("Document {} rejected: {}", document_id, exc)
            return
        if attempt >= settings.document_queue_max_attempts:
            await client.xadd(
                DEAD_LETTER_STREAM_KEY,
                {
                    **fields,
                    "attempt": str(attempt),
                    "error": str(exc)[:1000],
                    "failed_at": str(int(time.time())),
                },
                maxlen=10_000,
                approximate=True,
            )
            await _done(client, stream, message_id)
            await client.incr(f"{METRICS_PREFIX}dead_lettered")
            logger.error(
                "Document job moved to dead letter after {} attempts: {}",
                attempt,
                document_id,
            )
            return

        delay = min(
            settings.document_queue_retry_base_seconds * (2 ** (attempt - 1)),
            settings.document_queue_retry_max_seconds,
        )
        retry_at = time.time() + delay
        retry_payload = {**fields, "attempt": str(attempt)}
        await client.zadd(RETRY_ZSET_KEY, {json.dumps(retry_payload, sort_keys=True): retry_at})
        await _done(client, stream, message_id)
        await client.incr(f"{METRICS_PREFIX}retried")
        logger.warning(
            "Document job scheduled for retry {} in {}s (attempt {}/{}): {}",
            document_id,
            delay,
            attempt,
            settings.document_queue_max_attempts,
            exc,
        )
        return

    await _done(client, stream, message_id)
    await client.incr(f"{METRICS_PREFIX}succeeded")
    logger.info("Document job acknowledged: {}", message_id)


async def _drain_due_retries(client) -> None:
    due = await client.zrangebyscore(RETRY_ZSET_KEY, "-inf", time.time(), start=0, num=10)
    for raw_payload in due:
        await add_job(client, json.loads(raw_payload))
        # Enqueue before removal: a worker crash can duplicate a retry, but
        # cannot lose it. Document processing is idempotent for completed jobs.
        await client.zrem(RETRY_ZSET_KEY, raw_payload)


_PURGE_INTERVAL_SECONDS = 3600
_last_purge = 0.0


async def _purge_deleted_conversations() -> None:
    """Hourly: permanently remove conversations past the restore window."""
    global _last_purge
    import time
    from datetime import timedelta

    if time.monotonic() - _last_purge < _PURGE_INTERVAL_SECONDS:
        return
    _last_purge = time.monotonic()
    try:
        from app.services.generation.conversation_manager import conversation_store

        from app.services.tenancy import audit

        async with system_session("retention purge across organizations") as db:
            purged = await conversation_store.purge_deleted(
                db, older_than=timedelta(days=settings.conversation_delete_retention_days)
            )
            expired_audit = await audit.purge_expired(
                db, older_than=timedelta(days=settings.audit_retention_days)
            )
        if purged:
            logger.info("Purged {} conversations past the restore window", purged)
        if expired_audit:
            logger.info("Purged {} audit events past retention", expired_audit)
    except Exception as exc:  # retention must never stop document processing
        logger.error("Conversation purge failed: {}", type(exc).__name__)


async def run() -> None:
    client = aioredis.from_url(
        settings.redis_url,
        password=settings.redis_password or None,
        encoding="utf-8",
        decode_responses=True,
        socket_connect_timeout=5,
        socket_timeout=35,
        health_check_interval=30,
    )
    await client.ping()
    await _ensure_group(client)
    logger.info("Document worker ready as {}", CONSUMER_NAME)

    try:
        while True:
            await _purge_deleted_conversations()
            await _drain_due_retries(client)
            await metering.flush_if_due()
            worked = await _serve_round(client)
            worked = await _serve_shared(client) or worked
            if not worked:
                await asyncio.sleep(IDLE_SLEEP_SECONDS)
    finally:
        await metering.flush()
        await client.aclose()


if __name__ == "__main__":
    from app.core.log_redaction import configure_logging

    configure_logging()
    asyncio.run(run())
