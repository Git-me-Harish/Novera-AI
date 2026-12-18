"""An organization's own copy of its data, as one ZIP file its Owner downloads.

What is in it (``README.txt`` inside the archive says the same):

    manifest.json        what was exported, when, by whom, and every file's SHA-256
    organization.json    the organization and its branding
    members.json         members with their roles, and invitations
    knowledge.json       knowledge bases, groups, group members and grants
    documents.json       every document's details; ``file`` names its copy below
    documents/<id>/...   the original files as uploaded
    branding/...         logo and sign-in image files
    conversations.jsonl  one conversation per line, with its messages
    answer_keys.json     answer keys and their cases
    audit_log.jsonl      the organization's audit log, oldest first

What is never in it: password hashes, invitation and session tokens, AI
provider keys (organization settings are left out entirely), embeddings,
and server file paths. Everything is read through the request's session,
which row security binds to the Owner's organization, so nothing of another
organization can be in it even if a query here were wrong.

The archive is built on the data disk (``storage.exports_root``), streamed
to the Owner and deleted once sent; a crash leaves it to be swept at the
next start, and deleting the organization removes it too.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import zipfile
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable, Optional
from uuid import UUID, uuid4

from sqlalchemy import inspect as sa_inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.conversation import Conversation, ConversationMessage
from app.models.customization import OrganizationCustomization
from app.models.document import Document
from app.models.evaluation import EvalCase, EvalSet
from app.models.knowledge import Group, GroupMember, KnowledgeBase, KnowledgeBaseGrant
from app.models.organization import Organization
from app.models.tenancy import AuditEvent, OrganizationInvitation, OrganizationMembership
from app.models.user import User
from app.services import storage
from app.services.tenancy.audit import event_dict

FORMAT = "novera-organization-export"
VERSION = 1
_PAGE = 200

ORGANIZATION_FIELDS = ("id", "name", "slug", "display_name", "description", "is_active",
                       "max_users", "max_documents", "max_storage_gb", "created_at", "updated_at")
DOCUMENT_EXCLUDED = {"file_path"}
MESSAGE_EXCLUDED = {"search_vector"}
INVITATION_EXCLUDED = {"token_hash"}

README = """Novera organization export

manifest.json        what was exported, when, by whom, and every file's SHA-256
organization.json    the organization and its branding
members.json         members with their roles, and invitations
knowledge.json       knowledge bases, groups, group members and grants
documents.json       every document's details; "file" names its copy in documents/
documents/<id>/      the original files as uploaded
branding/            logo and sign-in image files
conversations.jsonl  one conversation per line, with its messages
answer_keys.json     answer keys and their cases
audit_log.jsonl      the organization's audit log, oldest first

Not included: passwords, sign-in and invitation tokens, AI provider keys,
search embeddings (they are rebuilt from the documents) and server paths.
"""


def _plain(value: Any) -> Any:
    if isinstance(value, (UUID, Decimal)):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_plain(v) for v in value]
    return value


def _row(obj: Any, *, exclude: Iterable[str] = (), only: Optional[Iterable[str]] = None) -> dict[str, Any]:
    # Attribute names, not column names: a column called "metadata" is mapped as doc_metadata.
    names = list(only) if only is not None else [a.key for a in sa_inspect(obj).mapper.column_attrs]
    skip = set(exclude)
    return {name: _plain(getattr(obj, name)) for name in names if name not in skip}


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


class _Archive:
    """A ZIP being written on disk, one entry at a time; big copies run off the event loop."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.zip = zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6)
        self.files: list[dict[str, Any]] = []

    def _record(self, name: str, data: bytes) -> None:
        self.files.append({"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})

    def text(self, name: str, body: str) -> None:
        data = body.encode("utf-8")
        self.zip.writestr(name, data)
        self._record(name, data)

    def lines(self, name: str) -> "_Lines":
        return _Lines(self, name)

    async def copy(self, name: str, source: Path) -> bool:
        if not source.is_file():
            return False

        def write() -> dict[str, Any]:
            digest, size = hashlib.sha256(), 0
            # Documents are mostly compressed already (PDF, DOCX, XLSX).
            with open(source, "rb") as reader, self.zip.open(
                zipfile.ZipInfo(name, date_time=datetime.now().timetuple()[:6]), "w", force_zip64=True,
            ) as writer:
                for block in iter(lambda: reader.read(1 << 16), b""):
                    digest.update(block)
                    size += len(block)
                    writer.write(block)
            return {"path": name, "bytes": size, "sha256": digest.hexdigest()}

        self.files.append(await asyncio.to_thread(write))
        return True

    def close(self) -> None:
        self.zip.close()


class _Lines:
    """A JSON Lines entry written as rows arrive, so a long history never sits in memory."""

    def __init__(self, archive: _Archive, name: str) -> None:
        self.archive, self.name = archive, name
        self.digest, self.size, self.count = hashlib.sha256(), 0, 0
        self.handle = archive.zip.open(name, "w", force_zip64=True)

    def write(self, value: Any) -> None:
        data = (json.dumps(value, ensure_ascii=False) + "\n").encode("utf-8")
        self.handle.write(data)
        self.digest.update(data)
        self.size += len(data)
        self.count += 1

    def close(self) -> None:
        self.handle.close()
        self.archive.files.append({"path": self.name, "bytes": self.size, "sha256": self.digest.hexdigest()})


def _safe_name(name: Optional[str], fallback: str) -> str:
    from app.utils.file_utils import FileHandler

    cleaned = FileHandler._sanitize_filename(name or "").strip(". ")
    return cleaned or fallback


async def build(db: AsyncSession, organization_id: UUID, *, exported_by: UUID) -> tuple[Path, dict[str, Any]]:
    """Write the organization's export to disk; returns the file and its manifest."""
    org = (await db.execute(select(Organization).where(Organization.id == organization_id))).scalar_one()
    root = storage.exports_root()
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{organization_id}-{uuid4().hex}.zip"
    archive = _Archive(path)
    counts: dict[str, int] = {}
    missing: list[str] = []
    try:
        archive.text("README.txt", README)

        customization = (await db.execute(select(OrganizationCustomization).where(
            OrganizationCustomization.organization_id == organization_id))).scalar_one_or_none()
        archive.text("organization.json", _dumps({
            "organization": _row(org, only=ORGANIZATION_FIELDS),
            "branding": _row(customization) if customization else None,
        }))
        if customization:
            for url in storage.branding_urls(customization):
                source = storage.branding_file(url, organization_id)
                if source is not None:
                    await archive.copy(f"branding/{source.name}", source)

        members = (await db.execute(
            select(OrganizationMembership, User).join(User, User.id == OrganizationMembership.user_id)
            .where(OrganizationMembership.organization_id == organization_id)
            .order_by(OrganizationMembership.created_at)
        )).all()
        invitations = (await db.execute(select(OrganizationInvitation).where(
            OrganizationInvitation.organization_id == organization_id
        ).order_by(OrganizationInvitation.created_at))).scalars().all()
        archive.text("members.json", _dumps({
            "members": [{
                "user_id": str(user.id), "email": user.email, "username": user.username,
                "full_name": user.full_name, "role": membership.role, "is_active": membership.is_active,
                "access_until": _plain(membership.access_until), "joined_at": _plain(membership.created_at),
                "last_login": _plain(user.last_login),
            } for membership, user in members],
            "invitations": [_row(i, exclude=INVITATION_EXCLUDED) for i in invitations],
        }))
        counts["members"], counts["invitations"] = len(members), len(invitations)

        bases = (await db.execute(select(KnowledgeBase).where(KnowledgeBase.organization_id == organization_id)
                                  .order_by(KnowledgeBase.created_at))).scalars().all()
        groups = (await db.execute(select(Group).where(Group.organization_id == organization_id)
                                   .order_by(Group.created_at))).scalars().all()
        group_members = (await db.execute(select(GroupMember).where(
            GroupMember.organization_id == organization_id))).scalars().all()
        grants = (await db.execute(select(KnowledgeBaseGrant).where(
            KnowledgeBaseGrant.organization_id == organization_id))).scalars().all()
        archive.text("knowledge.json", _dumps({
            "knowledge_bases": [_row(b) for b in bases], "groups": [_row(g) for g in groups],
            "group_members": [_row(m) for m in group_members], "grants": [_row(g) for g in grants],
        }))
        counts["knowledge_bases"], counts["groups"] = len(bases), len(groups)

        documents = (await db.execute(select(Document).where(Document.organization_id == organization_id)
                                      .order_by(Document.upload_date))).scalars().all()
        listed = []
        for document in documents:
            entry = _row(document, exclude=DOCUMENT_EXCLUDED)
            name = f"documents/{document.id}/{_safe_name(document.original_filename or document.filename, 'file')}"
            if document.file_path and await archive.copy(name, Path(document.file_path)):
                entry["file"] = name
            else:
                entry["file"] = None
                missing.append(str(document.id))
            listed.append(entry)
        archive.text("documents.json", _dumps(listed))
        counts["documents"] = len(documents)

        conversations = archive.lines("conversations.jsonl")
        offset = 0
        while True:
            page = (await db.execute(
                select(Conversation).where(Conversation.organization_id == organization_id)
                .order_by(Conversation.created_at, Conversation.id).offset(offset).limit(_PAGE)
            )).scalars().all()
            if not page:
                break
            messages = (await db.execute(
                select(ConversationMessage).where(
                    ConversationMessage.organization_id == organization_id,
                    ConversationMessage.conversation_id.in_([c.id for c in page]),
                ).order_by(ConversationMessage.conversation_id, ConversationMessage.sequence)
            )).scalars().all()
            by_conversation: dict[UUID, list[dict]] = {}
            for message in messages:
                by_conversation.setdefault(message.conversation_id, []).append(
                    _row(message, exclude=MESSAGE_EXCLUDED))
            for conversation in page:
                conversations.write({**_row(conversation), "messages": by_conversation.get(conversation.id, [])})
            offset += len(page)
        conversations.close()
        counts["conversations"] = conversations.count

        sets = (await db.execute(select(EvalSet).where(EvalSet.organization_id == organization_id)
                                 .order_by(EvalSet.created_at))).scalars().all()
        cases = (await db.execute(select(EvalCase).where(EvalCase.organization_id == organization_id)
                                  .order_by(EvalCase.key))).scalars().all()
        archive.text("answer_keys.json", _dumps([
            {**_row(s), "cases": [_row(c) for c in cases if c.set_id == s.id]} for s in sets
        ]))
        counts["answer_keys"] = len(sets)

        audit_log = archive.lines("audit_log.jsonl")
        offset = 0
        while True:
            page = (await db.execute(
                select(AuditEvent).where(AuditEvent.organization_id == organization_id)
                .order_by(AuditEvent.created_at, AuditEvent.id).offset(offset).limit(1000)
            )).scalars().all()
            if not page:
                break
            for event in page:
                audit_log.write(event_dict(event))
            offset += len(page)
        audit_log.close()
        counts["audit_events"] = audit_log.count

        manifest = {
            "format": FORMAT, "version": VERSION, "organization_id": str(organization_id),
            "organization_name": org.name, "exported_at": datetime.now(timezone.utc).isoformat(),
            "exported_by": str(exported_by), "counts": counts, "missing_files": missing,
            "files": list(archive.files),
        }
        archive.text("manifest.json", _dumps(manifest))
        archive.close()
    except BaseException:
        archive.close()
        path.unlink(missing_ok=True)
        raise
    manifest["bytes"] = path.stat().st_size
    return path, manifest


__all__ = ["FORMAT", "README", "VERSION", "build"]
