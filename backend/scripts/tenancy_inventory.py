"""Read-only inventory of how data is spread across organizations.

Run it before any Phase 6 migration, on the environment that will be
migrated, so the migration plan rests on counts instead of assumptions:

    cd backend            # /app inside the production container
    python -m scripts.tenancy_inventory > inventory.json

It prints counts and consistency checks only: no names unless
``--show-names``, and never emails, file names, document text or tokens.
Every query runs inside a READ ONLY transaction with a statement timeout,
so it cannot change data even by mistake. Keep the output out of the
repository (``*inventory*`` files are ignored by git).

What it answers:

* how many people, documents, chunks, conversations and answer keys each
  organization holds, and which one is the "default" organization;
* where platform accounts live (today they sit inside an organization);
* rows whose organization disagrees with a related row's organization (for
  example a document uploaded by someone in another organization), which a
  row-level-security migration would otherwise strand or expose;
* stored files that no document points to, documents whose file is missing,
  and files kept under a person's folder in another organization.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from sqlalchemy import text

# Every check returns one number: how many rows break the rule. All should be 0.
#
# Since memberships (20261213_memberships) a person may belong to several
# organizations and keeps their account when they leave one, so who uploaded,
# edited or invited is history, not a rule: those are not checked. What must
# hold is that live data owned by a person (conversations) belongs to a
# current member. On an older schema the membership checks report that the
# table is missing.
CONSISTENCY_CHECKS = {
    "documents_whose_uploader_is_gone": """
        SELECT count(*) FROM documents d LEFT JOIN users u ON u.id = d.uploaded_by
        WHERE u.id IS NULL""",
    "chunks_without_a_document": """
        SELECT count(*) FROM chunks c LEFT JOIN documents d ON d.id = c.document_id WHERE d.id IS NULL""",
    "chunk_edits_whose_document_disagrees_with_the_chunk": """
        SELECT count(*) FROM chunk_edit_history h LEFT JOIN chunks c ON c.id = h.chunk_id
        WHERE c.id IS NOT NULL AND c.document_id <> h.document_id""",
    "chunk_edits_whose_chunk_is_gone": """
        SELECT count(*) FROM chunk_edit_history h LEFT JOIN chunks c ON c.id = h.chunk_id WHERE c.id IS NULL""",
    "conversations_owned_by_someone_not_a_member": """
        SELECT count(*) FROM conversations c WHERE NOT EXISTS (
            SELECT 1 FROM organization_memberships m
            WHERE m.user_id = c.user_id AND m.organization_id = c.organization_id)""",
    "memberships_held_by_staff_accounts": """
        SELECT count(*) FROM organization_memberships m JOIN users u ON u.id = m.user_id
        WHERE u.role IN ('platform', 'super_admin')""",
    "messages_whose_org_disagrees_with_their_conversation": """
        SELECT count(*) FROM conversation_messages m JOIN conversations c ON c.id = m.conversation_id
        WHERE m.organization_id <> c.organization_id""",
    "answer_key_cases_whose_org_disagrees_with_their_set": """
        SELECT count(*) FROM eval_cases e JOIN eval_sets s ON s.id = e.set_id
        WHERE e.organization_id <> s.organization_id""",
    "answer_key_cases_citing_another_orgs_chunks": """
        SELECT count(DISTINCT e.id) FROM eval_cases e
        CROSS JOIN LATERAL jsonb_array_elements_text(e.source_chunk_ids) AS ref(chunk_id)
        JOIN chunks c ON c.id::text = ref.chunk_id JOIN documents d ON d.id = c.document_id
        WHERE d.organization_id <> e.organization_id""",
    "organizations_with_more_than_one_branding_row": """
        SELECT count(*) FROM (SELECT organization_id FROM organization_customizations
        GROUP BY organization_id HAVING count(*) > 1) x""",
    "people_without_an_org_who_are_not_platform_accounts": """
        SELECT count(*) FROM users u WHERE u.role NOT IN ('platform', 'super_admin')
        AND NOT EXISTS (SELECT 1 FROM organization_memberships m WHERE m.user_id = u.id)""",
    "inactive_people_with_live_refresh_tokens": """
        SELECT count(DISTINCT u.id) FROM users u JOIN refresh_tokens r ON r.user_id = u.id
        WHERE NOT u.is_active AND NOT r.revoked AND r.expires_at > now()""",
    "emails_differing_only_in_case": """
        SELECT count(*) FROM (SELECT lower(email) FROM users GROUP BY lower(email) HAVING count(*) > 1) x""",
}

# (label, SQL returning organization_id and a count) for the per-organization table.
PER_ORG_COUNTS = {
    "people": "SELECT organization_id, count(*) FROM organization_memberships GROUP BY 1",
    "active_people": """SELECT organization_id, count(*) FROM organization_memberships
                 WHERE is_active AND (access_until IS NULL OR access_until > now()) GROUP BY 1""",
    "people_in_other_organizations_too": """SELECT m.organization_id, count(*) FROM organization_memberships m
                 WHERE EXISTS (SELECT 1 FROM organization_memberships o
                               WHERE o.user_id = m.user_id AND o.organization_id <> m.organization_id)
                 GROUP BY 1""",
    "documents": "SELECT organization_id, count(*) FROM documents GROUP BY 1",
    "document_bytes": "SELECT organization_id, coalesce(sum(file_size_bytes), 0) FROM documents GROUP BY 1",
    "chunks": """SELECT d.organization_id, count(*) FROM chunks c
                 JOIN documents d ON d.id = c.document_id GROUP BY 1""",
    "chunks_without_embedding": """SELECT d.organization_id, count(*) FROM chunks c
                 JOIN documents d ON d.id = c.document_id WHERE c.embedding IS NULL GROUP BY 1""",
    "edited_chunks": """SELECT d.organization_id, count(*) FROM chunks c
                 JOIN documents d ON d.id = c.document_id WHERE c.is_edited GROUP BY 1""",
    "conversations": "SELECT organization_id, count(*) FROM conversations GROUP BY 1",
    "deleted_conversations": "SELECT organization_id, count(*) FROM conversations WHERE deleted_at IS NOT NULL GROUP BY 1",
    "messages": "SELECT organization_id, count(*) FROM conversation_messages GROUP BY 1",
    "answer_keys": "SELECT organization_id, count(*) FROM eval_sets GROUP BY 1",
    "answer_key_cases": "SELECT organization_id, count(*) FROM eval_cases GROUP BY 1",
    "open_invitations": """SELECT organization_id, count(*) FROM organization_invitations
                 WHERE accepted_at IS NULL AND revoked_at IS NULL AND expires_at > now() GROUP BY 1""",
    "audit_events": "SELECT organization_id, count(*) FROM audit_events GROUP BY 1",
    "cached_answers": "SELECT organization_id, count(*) FROM response_cache_entries GROUP BY 1",
    "branding_rows": "SELECT organization_id, count(*) FROM organization_customizations GROUP BY 1",
}

TABLES = [
    "organizations", "users", "documents", "chunks", "chunk_edit_history", "conversations",
    "conversation_messages", "eval_sets", "eval_cases", "organization_invitations",
    "organization_customizations", "response_cache_entries", "audit_events", "refresh_tokens",
    "password_reset_tokens", "email_verification_tokens", "platform_role_assignments", "support_grants",
    "organization_memberships",
]


def _key(value) -> str:
    return "none" if value is None else str(value)


class _Reader:
    """Runs each query in its own savepoint. A query that needs a table or
    column this database does not have yet (an older release) is recorded
    under ``not_applicable`` instead of ending the whole report."""

    def __init__(self, db):
        self.db = db
        self.not_applicable: list[str] = []

    async def rows(self, label: str, sql: str, params: dict | None = None):
        from sqlalchemy.exc import DBAPIError

        try:
            async with self.db.begin_nested():
                return (await self.db.execute(text(sql), params or {})).all()
        except DBAPIError as exc:
            if "does not exist" not in str(exc.orig):
                raise
            self.not_applicable.append(label)
            return None


async def _collect(db, show_names: bool) -> dict:
    await db.execute(text("SET TRANSACTION READ ONLY"))
    await db.execute(text("SET LOCAL statement_timeout = '60s'"))
    read = _Reader(db)

    revision = (await db.execute(text("SELECT string_agg(version_num, ',') FROM alembic_version"))).scalar()
    orgs = (await db.execute(text(
        "SELECT id, name, is_active, created_at FROM organizations ORDER BY created_at"
    ))).all()
    suspended = {org_id for (org_id,) in (await read.rows(
        "suspended", "SELECT id FROM organizations WHERE suspended_at IS NOT NULL") or [])}

    per_org: dict[str, dict] = defaultdict(dict)
    for org_id, name, active, created in orgs:
        entry = per_org[_key(org_id)]
        entry.update({"is_default": name == "default", "active": bool(active), "suspended": org_id in suspended,
                      "created": created.date().isoformat() if created else None})
        if show_names:
            entry["name"] = name
    for label, sql in PER_ORG_COUNTS.items():
        for org_id, count in (await read.rows(label, sql) or []):
            per_org[_key(org_id)][label] = int(count)
    for org_id, role, count in (await read.rows(
        "people_by_role", "SELECT organization_id, role, count(*) FROM organization_memberships GROUP BY 1, 2"
    ) or []):
        per_org[_key(org_id)].setdefault("people_by_role", {})[role] = int(count)
    for org_id, provider, model, dims, count in (await read.rows("embedding_models",
        """SELECT d.organization_id, c.embedding_provider, c.embedding_model, c.embedding_dimensions, count(*)
           FROM chunks c JOIN documents d ON d.id = c.document_id
           WHERE c.embedding IS NOT NULL GROUP BY 1, 2, 3, 4"""
    ) or []):
        per_org[_key(org_id)].setdefault("embedding_models", {})[f"{provider}:{model}@{dims}"] = int(count)
    for org_id, status, count in (await read.rows(
        "documents_by_status", "SELECT organization_id, status, count(*) FROM documents GROUP BY 1, 2"
    ) or []):
        per_org[_key(org_id)].setdefault("documents_by_status", {})[status] = int(count)

    platform_accounts = {
        _key(org_id): int(count) for org_id, count in (await read.rows("platform_accounts",
            # 'super_admin' before the platform-roles migration, 'platform' after it.
            "SELECT organization_id, count(*) FROM users WHERE role IN ('platform', 'super_admin') GROUP BY 1"
        ) or [])
    }
    checks = {}
    for name, sql in CONSISTENCY_CHECKS.items():
        result = await read.rows(name, sql)
        if result is not None:
            checks[name] = int(result[0][0] or 0)
    sizes = {}
    for table in TABLES:
        result = await read.rows(f"table:{table}",
                                 f"SELECT (SELECT count(*) FROM {table}), pg_total_relation_size('{table}')")
        if result is not None:
            sizes[table] = {"rows": int(result[0][0]), "bytes": int(result[0][1])}

    documents = (await db.execute(text(
        "SELECT d.id, d.organization_id, d.file_path FROM documents d"
    ))).all()
    user_orgs = {str(uid): _key(oid) for uid, oid in (await db.execute(text(
        "SELECT id, organization_id FROM users"
    ))).all()}

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "schema_revision": revision,
        "organizations": len(orgs),
        "default_organization_ids": [k for k, v in per_org.items() if v.get("is_default")],
        "platform_accounts_by_home_org": platform_accounts,
        "per_organization": dict(per_org),
        "consistency_checks": checks,
        "consistency_problems": sum(1 for v in checks.values() if v),
        "not_applicable": read.not_applicable,
        "tables": sizes,
        "_documents": documents,
        "_user_orgs": user_orgs,
    }


def _inspect_files(upload_dir: Path, documents, user_orgs: dict) -> dict:
    """Compare the upload folder with the documents table. Reads names only, never contents."""
    if not upload_dir.is_dir():
        return {"upload_dir_found": False}
    root = upload_dir.resolve()
    branding = root / "branding"
    on_disk: set[Path] = set()
    branding_files = 0
    for folder, _dirs, files in os.walk(root):
        for name in files:
            path = (Path(folder) / name).resolve()
            if branding in path.parents:
                branding_files += 1
            else:
                on_disk.add(path)

    referenced: set[Path] = set()
    missing = outside = under_other_org = 0
    per_org_files: Counter = Counter()
    for _doc_id, org_id, file_path in documents:
        path = Path(file_path)
        path = (path if path.is_absolute() else Path.cwd() / path).resolve()
        referenced.add(path)
        if root not in path.parents:
            outside += 1
        if not path.exists():
            missing += 1
        per_org_files[_key(org_id)] += 1
        owner_folder = path.parent.name
        try:
            UUID(owner_folder)
        except ValueError:
            continue
        if owner_folder in user_orgs and user_orgs[owner_folder] != _key(org_id):
            under_other_org += 1
    return {
        "upload_dir_found": True,
        "files_on_disk": len(on_disk),
        "branding_files": branding_files,
        "documents_whose_file_is_missing": missing,
        "documents_stored_outside_the_upload_dir": outside,
        "files_no_document_points_to": len(on_disk - referenced),
        "documents_under_a_person_folder_in_another_org": under_other_org,
    }


async def run(show_names: bool, upload_dir: str | None) -> dict:
    from app.core.config import settings
    from app.db.row_security import system_session
    from app.db.session import engine

    engine.sync_engine.echo = False  # DEBUG=true would print SQL into the report
    async with system_session("tenancy inventory (read only)") as db:
        async with db.begin():
            report = await _collect(db, show_names)
    documents = report.pop("_documents")
    user_orgs = report.pop("_user_orgs")
    report["files"] = _inspect_files(Path(upload_dir or settings.upload_dir), documents, user_orgs)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--show-names", action="store_true",
                        help="include organization names (they identify customers; share with care)")
    parser.add_argument("--upload-dir", help="override UPLOAD_DIR")
    args = parser.parse_args(argv)
    # Keep the report alone on stdout.
    from loguru import logger

    logger.remove()
    logger.add(sys.stderr, level="WARNING")
    report = asyncio.run(run(args.show_names, args.upload_dir))
    json.dump(report, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 1 if report["consistency_problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
