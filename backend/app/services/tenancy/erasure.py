"""Everything a deleted organization leaves outside its database rows, and the check that nothing is left.

``lifecycle.delete_permanently`` deletes the rows in one transaction. After
the commit, ``sweep`` removes what the rows pointed at or what was derived
from them:

* files: its documents (wherever they were stored), its folder, its logos,
  and any export still being sent;
* Redis: every key under the organization's prefixes (cached answers,
  query embeddings, conversation context, starter questions, rate limits,
  answers in preparation, settings change counter, export limits);
* document jobs: queued, retrying and dead-lettered.

``residue`` then looks again, independently: every table with an
organization column, and every table with a document column for the
organization's documents (both read from the live schema, so a table added
later is covered without changing this file), the disk, Redis and the job
streams.
Anything it finds is reported to the staff member who deleted the
organization and logged as an error.

The platform audit log keeps its record of the organization (rows with no
``organization_id`` and the organization as ``subject_organization_id``):
that is the tombstone of who deleted what and when, and it holds no
customer content.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any, Iterable

from loguru import logger
from sqlalchemy import text

from app.core.redis_manager import redis_manager
from app.services import storage

# Every Redis key holding an organization's data starts with one of these.
# A new cache keyed by organization must add its prefix here; the tests
# build each producer's key and check it is covered.
TENANT_KEY_PATTERNS = (
    "llm_cache:{org}:*",
    "embedding_cache:query:{org}:*",
    "ctx:{org}:*",
    "starters:v1:{org}:*",
    "rl_sw:org:{org}:*",
    "rl_fw:org:{org}:*",
    "org_day:{org}:*",
    "export:{org}:*",
    "inflight:{org}:*",
    "org_cfg:{org}:*",
)
# Columns that tie a row to an organization. The platform audit log's
# ``subject_organization_id`` is left out on purpose: it is the tombstone.
ORGANIZATION_COLUMNS = ("organization_id", "last_organization_id")
DOCUMENT_COLUMN = "document_id"
_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*$")


def key_patterns(organization_id: Any) -> list[str]:
    org = str(organization_id)
    return [pattern.format(org=org) for pattern in TENANT_KEY_PATTERNS]


def _remove_tree(folder: Path) -> int:
    if not folder.is_dir():
        return 0
    count = sum(1 for p in folder.rglob("*") if p.is_file())
    shutil.rmtree(folder)
    return count


def _folders(organization_id: Any) -> list[Path]:
    return [storage.organization_dir(organization_id), storage.branding_dir(organization_id)]


async def sweep(organization_id: Any, *, document_files: Iterable[Path], branding_urls: Iterable[str],
                document_ids: Iterable[Any]) -> dict[str, Any]:
    """Remove a deleted organization's files, Redis keys and jobs. Never raises: failures are reported."""
    from app.services.document_processing.job_queue import document_job_queue

    removed = {"files_removed": 0, "redis_keys_removed": 0, "jobs_removed": 0}
    errors: list[str] = []

    files = [Path(p) for p in document_files]
    files += [p for p in (storage.branding_file(u, organization_id) for u in branding_urls) if p]
    files += storage.legacy_branding_files(organization_id) + storage.export_files(organization_id)
    for path in files:
        try:
            removed["files_removed"] += int(storage.remove_file(path))
        except OSError as exc:
            errors.append(f"file: {type(exc).__name__}")
    for folder in _folders(organization_id):
        try:
            removed["files_removed"] += _remove_tree(folder)
        except OSError as exc:
            errors.append(f"folder: {type(exc).__name__}")

    try:
        for pattern in key_patterns(organization_id):
            removed["redis_keys_removed"] += await redis_manager.delete_matching(pattern)
    except Exception as exc:
        errors.append(f"redis: {type(exc).__name__}")
    try:
        removed["jobs_removed"] = await document_job_queue.purge_organization(organization_id, document_ids)
    except Exception as exc:
        errors.append(f"jobs: {type(exc).__name__}")
    # Usage counted but not yet written (other processes drop theirs when
    # the write finds the organization gone).
    from app.services.tenancy import metering

    metering.forget(organization_id)

    for error in errors:
        logger.error(f"Deleting organization {organization_id}: could not remove everything ({error})")
    return {**removed, "errors": errors}


async def _database_rows(organization_id: Any, document_ids: list[str]) -> dict[str, int]:
    """Rows still tied to the organization, or to one of its documents (some tables, such as
    chunk edit history, only name the document)."""
    from app.db.row_security import system_session

    found: dict[str, int] = {}
    async with system_session(f"residue scan after deleting organization {organization_id}") as db:
        columns = (await db.execute(text(
            "SELECT c.table_name, c.column_name FROM information_schema.columns c "
            "JOIN information_schema.tables t ON t.table_schema = c.table_schema AND t.table_name = c.table_name "
            "WHERE c.table_schema = 'public' AND t.table_type = 'BASE TABLE' "
            "AND c.column_name = ANY(:names) ORDER BY c.table_name"
        ), {"names": [*ORGANIZATION_COLUMNS, DOCUMENT_COLUMN]})).all()
        for table, column in columns:
            if not (_IDENTIFIER.match(table) and _IDENTIFIER.match(column)):
                continue
            if column == DOCUMENT_COLUMN:
                if not document_ids:
                    continue
                sql, params = (f'SELECT count(*) FROM "{table}" WHERE "{column}" = ANY(CAST(:docs AS uuid[]))',
                               {"docs": document_ids})
            else:
                sql, params = (f'SELECT count(*) FROM "{table}" WHERE "{column}" = CAST(:org AS uuid)',
                               {"org": str(organization_id)})
            count = (await db.execute(text(sql), params)).scalar_one()
            if count:
                found[f"{table}.{column}"] = count
    return found


async def residue(organization_id: Any, *, document_files: Iterable[Path] = (),
                  document_ids: Iterable[Any] = ()) -> dict[str, Any]:
    """What is still stored for an organization that should be gone. All zero means nothing."""
    from app.services.document_processing.job_queue import document_job_queue

    document_ids = list(document_ids)
    errors: list[str] = []
    rows: dict[str, int] = {}
    try:
        rows = await _database_rows(organization_id, [str(d) for d in document_ids])
    except Exception as exc:
        errors.append(f"database: {type(exc).__name__}")

    files = sum(1 for p in document_files if Path(p).exists())
    files += sum(1 for folder in _folders(organization_id) if folder.exists())
    files += len(storage.legacy_branding_files(organization_id)) + len(storage.export_files(organization_id))

    keys = jobs = 0
    try:
        for pattern in key_patterns(organization_id):
            keys += len(await redis_manager.matching(pattern))
    except Exception as exc:
        errors.append(f"redis: {type(exc).__name__}")
    try:
        jobs = await document_job_queue.count_organization_jobs(organization_id, document_ids)
    except Exception as exc:
        errors.append(f"jobs: {type(exc).__name__}")

    return {"database_rows": sum(rows.values()), "tables": rows, "files": files,
            "redis_keys": keys, "jobs": jobs, "errors": errors}


def is_clean(found: dict[str, Any]) -> bool:
    return not (found["database_rows"] or found["files"] or found["redis_keys"] or found["jobs"]
                or found["errors"])


__all__ = ["ORGANIZATION_COLUMNS", "TENANT_KEY_PATTERNS", "is_clean", "key_patterns", "residue", "sweep"]
