"""Knowledge bases, groups and who may read what (Phase 6f).

Owners and administrators reach every base. Members reach the bases open to
the whole organization and the bases granted to a group they belong to.
Every organization has one General base: it is open to everyone, cannot be
closed or deleted, and takes every upload that names no base.

Everything here acts on the caller's own organization. A base, group,
person or document of another organization is indistinguishable from a
missing one (404).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import get_current_admin_user
from app.api.dependencies.authorization import tenant_of
from app.core.permissions import permissions_for
from app.core.principal import Principal
from app.db.session import get_db
from app.models.document import Document
from app.models.knowledge import Group, GroupMember, KnowledgeBase, KnowledgeBaseGrant
from app.models.tenancy import OrganizationMembership
from app.models.user import User
from app.services.knowledge.access import base_in_organization, general_base
from app.services.tenancy import audit
from app.services.tenancy.audit import Action

router = APIRouter()

NAME_MAX = 120
DESCRIPTION_MAX = 2000
MAX_IDS = 500


class BaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=NAME_MAX)
    description: Optional[str] = Field(default=None, max_length=DESCRIPTION_MAX)
    open_to_organization: bool = False


class BaseUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=NAME_MAX)
    description: Optional[str] = Field(default=None, max_length=DESCRIPTION_MAX)
    open_to_organization: Optional[bool] = None

    @model_validator(mode="after")
    def at_least_one(self) -> "BaseUpdate":
        if self.name is None and self.description is None and self.open_to_organization is None:
            raise ValueError("Provide name, description or open_to_organization")
        return self


class GroupCreate(BaseModel):
    name: str = Field(min_length=1, max_length=NAME_MAX)
    description: Optional[str] = Field(default=None, max_length=DESCRIPTION_MAX)


class GroupUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=NAME_MAX)
    description: Optional[str] = Field(default=None, max_length=DESCRIPTION_MAX)

    @model_validator(mode="after")
    def at_least_one(self) -> "GroupUpdate":
        if self.name is None and self.description is None:
            raise ValueError("Provide name or description")
        return self


class GroupIds(BaseModel):
    group_ids: list[UUID] = Field(default_factory=list, max_length=MAX_IDS)


class UserIds(BaseModel):
    user_ids: list[UUID] = Field(default_factory=list, max_length=MAX_IDS)


class DocumentMove(BaseModel):
    knowledge_base_id: UUID


MAX_MOVE = 200


class DocumentsMove(BaseModel):
    document_ids: list[UUID] = Field(min_length=1, max_length=MAX_MOVE)
    knowledge_base_id: UUID


def _name(value: str) -> str:
    name = " ".join(value.split())
    if not name:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Name cannot be blank")
    return name


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _commit_unique(db: AsyncSession, what: str) -> None:
    """Commit; a name already taken in the organization is a 409, not a 500."""
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, f"A {what} with this name already exists")


async def _base(db: AsyncSession, org: UUID, base_id: UUID) -> KnowledgeBase:
    base = await base_in_organization(db, org, base_id)
    if base is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Knowledge base not found")
    return base


async def _group(db: AsyncSession, org: UUID, group_id: UUID) -> Group:
    group = (await db.execute(
        select(Group).where(Group.id == group_id, Group.organization_id == org)
    )).scalar_one_or_none()
    if group is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Group not found")
    return group


async def _groups_in_organization(db: AsyncSession, org: UUID, ids: list[UUID]) -> list[UUID]:
    wanted = list(dict.fromkeys(ids))
    found = set((await db.execute(
        select(Group.id).where(Group.organization_id == org, Group.id.in_(wanted))
    )).scalars().all()) if wanted else set()
    if len(found) != len(wanted):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Group not found")
    return wanted


async def _members_of_organization(db: AsyncSession, org: UUID, ids: list[UUID]) -> list[UUID]:
    wanted = list(dict.fromkeys(ids))
    found = set((await db.execute(
        select(OrganizationMembership.user_id).where(
            OrganizationMembership.organization_id == org,
            OrganizationMembership.user_id.in_(wanted),
        )
    )).scalars().all()) if wanted else set()
    if len(found) != len(wanted):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Person not found in this organization")
    return wanted


def _base_dict(base: KnowledgeBase, documents: int, group_ids: list[UUID]) -> dict:
    return {
        "id": str(base.id),
        "name": base.name,
        "description": base.description,
        "is_default": base.is_default,
        "open_to_organization": base.open_to_organization,
        "document_count": documents,
        "group_ids": [str(g) for g in group_ids],
        "created_at": base.created_at.isoformat() if base.created_at else None,
        "updated_at": base.updated_at.isoformat() if base.updated_at else None,
    }


async def _base_view(db: AsyncSession, base: KnowledgeBase) -> dict:
    documents = (await db.execute(
        select(func.count(Document.id)).where(Document.knowledge_base_id == base.id,
                                              Document.organization_id == base.organization_id)
    )).scalar_one()
    groups = (await db.execute(
        select(KnowledgeBaseGrant.group_id).where(KnowledgeBaseGrant.knowledge_base_id == base.id)
    )).scalars().all()
    return _base_dict(base, documents, sorted(groups, key=str))


# ── knowledge bases ──────────────────────────────────────────────────────────

@router.get("/knowledge-bases")
async def list_knowledge_bases(
    db: AsyncSession = Depends(get_db),
    user: Principal = Depends(get_current_admin_user),
):
    """Every base of the organization, General first, with document counts and granted groups."""
    org = tenant_of(user)
    await general_base(db, org)
    await db.commit()
    bases = (await db.execute(
        select(KnowledgeBase).where(KnowledgeBase.organization_id == org)
        .order_by(KnowledgeBase.is_default.desc(), func.lower(KnowledgeBase.name))
    )).scalars().all()
    counts = dict((await db.execute(
        select(Document.knowledge_base_id, func.count(Document.id))
        .where(Document.organization_id == org).group_by(Document.knowledge_base_id)
    )).all())
    grants: dict[UUID, list[UUID]] = {}
    for base_id, group_id in (await db.execute(
        select(KnowledgeBaseGrant.knowledge_base_id, KnowledgeBaseGrant.group_id)
        .where(KnowledgeBaseGrant.organization_id == org)
    )).all():
        grants.setdefault(base_id, []).append(group_id)
    return {"items": [_base_dict(b, counts.get(b.id, 0), sorted(grants.get(b.id, []), key=str)) for b in bases]}


@router.post("/knowledge-bases", status_code=status.HTTP_201_CREATED)
async def create_knowledge_base(
    body: BaseCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: Principal = Depends(get_current_admin_user),
):
    org = tenant_of(user)
    await general_base(db, org)  # the General base exists before any other
    base = KnowledgeBase(organization_id=org, name=_name(body.name), description=body.description,
                         is_default=False, open_to_organization=body.open_to_organization,
                         created_by=user.id)
    db.add(base)
    await db.flush()
    audit.record(db, Action.KNOWLEDGE_BASE_CREATED, actor=user, target_type="knowledge_base",
                 target_id=base.id, details={"name": base.name, "open_to_organization": base.open_to_organization},
                 request=request)
    await _commit_unique(db, "knowledge base")
    return await _base_view(db, base)


@router.patch("/knowledge-bases/{knowledge_base_id}")
async def update_knowledge_base(
    knowledge_base_id: UUID,
    body: BaseUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: Principal = Depends(get_current_admin_user),
):
    org = tenant_of(user)
    base = await _base(db, org, knowledge_base_id)
    if base.is_default and body.open_to_organization is False:
        raise HTTPException(status.HTTP_409_CONFLICT, "The General knowledge base is always open to everyone")
    changes: dict = {}
    if body.name is not None and _name(body.name) != base.name:
        changes["name"] = base.name = _name(body.name)
    if body.description is not None and body.description != base.description:
        base.description = body.description
        changes["description"] = True
    if body.open_to_organization is not None and body.open_to_organization != base.open_to_organization:
        changes["open_to_organization"] = base.open_to_organization = body.open_to_organization
    if changes:
        base.updated_at = _now()
        audit.record(db, Action.KNOWLEDGE_BASE_UPDATED, actor=user, target_type="knowledge_base",
                     target_id=base.id, details=changes, request=request)
        await _commit_unique(db, "knowledge base")
    return await _base_view(db, base)


@router.delete("/knowledge-bases/{knowledge_base_id}")
async def delete_knowledge_base(
    knowledge_base_id: UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: Principal = Depends(get_current_admin_user),
):
    """Only an empty base can go: move or delete its documents first."""
    org = tenant_of(user)
    base = await _base(db, org, knowledge_base_id)
    if base.is_default:
        raise HTTPException(status.HTTP_409_CONFLICT, "The General knowledge base cannot be deleted")
    documents = (await db.execute(
        select(func.count(Document.id)).where(Document.knowledge_base_id == base.id,
                                              Document.organization_id == org)
    )).scalar_one()
    if documents:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Move or delete this knowledge base's documents before deleting it")
    name = base.name
    await db.delete(base)
    audit.record(db, Action.KNOWLEDGE_BASE_DELETED, actor=user, target_type="knowledge_base",
                 target_id=knowledge_base_id, details={"name": name}, request=request)
    try:
        await db.commit()
    except IntegrityError:  # a document arrived in the meantime
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Move or delete this knowledge base's documents before deleting it")
    return {"deleted": True}


@router.put("/knowledge-bases/{knowledge_base_id}/groups")
async def set_knowledge_base_groups(
    knowledge_base_id: UUID,
    body: GroupIds,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: Principal = Depends(get_current_admin_user),
):
    """Replace the groups that may read this base."""
    org = tenant_of(user)
    base = await _base(db, org, knowledge_base_id)
    wanted = await _groups_in_organization(db, org, body.group_ids)
    current = set((await db.execute(
        select(KnowledgeBaseGrant.group_id).where(KnowledgeBaseGrant.knowledge_base_id == base.id)
    )).scalars().all())
    added, removed = [g for g in wanted if g not in current], [g for g in current if g not in set(wanted)]
    if removed:
        await db.execute(delete(KnowledgeBaseGrant).where(
            KnowledgeBaseGrant.knowledge_base_id == base.id, KnowledgeBaseGrant.group_id.in_(removed)))
    for group_id in added:
        db.add(KnowledgeBaseGrant(knowledge_base_id=base.id, group_id=group_id, organization_id=org,
                                  granted_by=user.id))
    if added or removed:
        audit.record(db, Action.KNOWLEDGE_BASE_ACCESS_CHANGED, actor=user, target_type="knowledge_base",
                     target_id=base.id,
                     details={"added_groups": [str(g) for g in added], "removed_groups": [str(g) for g in removed]},
                     request=request)
        await db.commit()
    return await _base_view(db, base)


# ── groups ───────────────────────────────────────────────────────────────────

async def _group_view(db: AsyncSession, group: Group) -> dict:
    members = (await db.execute(
        select(User.id, User.email, User.full_name)
        .join(GroupMember, GroupMember.user_id == User.id)
        .where(GroupMember.group_id == group.id)
        .order_by(func.lower(User.email))
    )).all()
    bases = (await db.execute(
        select(KnowledgeBaseGrant.knowledge_base_id).where(KnowledgeBaseGrant.group_id == group.id)
    )).scalars().all()
    return {
        "id": str(group.id),
        "name": group.name,
        "description": group.description,
        "members": [{"user_id": str(i), "email": e, "full_name": n} for i, e, n in members],
        "knowledge_base_ids": sorted(str(b) for b in bases),
        "created_at": group.created_at.isoformat() if group.created_at else None,
    }


@router.get("/knowledge-groups")
async def list_knowledge_groups(
    db: AsyncSession = Depends(get_db),
    user: Principal = Depends(get_current_admin_user),
):
    org = tenant_of(user)
    groups = (await db.execute(
        select(Group).where(Group.organization_id == org).order_by(func.lower(Group.name))
    )).scalars().all()
    return {"items": [await _group_view(db, g) for g in groups]}


@router.post("/knowledge-groups", status_code=status.HTTP_201_CREATED)
async def create_knowledge_group(
    body: GroupCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: Principal = Depends(get_current_admin_user),
):
    org = tenant_of(user)
    group = Group(organization_id=org, name=_name(body.name), description=body.description, created_by=user.id)
    db.add(group)
    await db.flush()
    audit.record(db, Action.KNOWLEDGE_GROUP_CREATED, actor=user, target_type="knowledge_group",
                 target_id=group.id, details={"name": group.name}, request=request)
    await _commit_unique(db, "group")
    return await _group_view(db, group)


@router.patch("/knowledge-groups/{group_id}")
async def update_knowledge_group(
    group_id: UUID,
    body: GroupUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: Principal = Depends(get_current_admin_user),
):
    org = tenant_of(user)
    group = await _group(db, org, group_id)
    changes: dict = {}
    if body.name is not None and _name(body.name) != group.name:
        changes["name"] = group.name = _name(body.name)
    if body.description is not None and body.description != group.description:
        group.description = body.description
        changes["description"] = True
    if changes:
        group.updated_at = _now()
        audit.record(db, Action.KNOWLEDGE_GROUP_UPDATED, actor=user, target_type="knowledge_group",
                     target_id=group.id, details=changes, request=request)
        await _commit_unique(db, "group")
    return await _group_view(db, group)


@router.delete("/knowledge-groups/{group_id}")
async def delete_knowledge_group(
    group_id: UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: Principal = Depends(get_current_admin_user),
):
    """Its members lose the bases granted only through it."""
    org = tenant_of(user)
    group = await _group(db, org, group_id)
    name = group.name
    await db.delete(group)
    audit.record(db, Action.KNOWLEDGE_GROUP_DELETED, actor=user, target_type="knowledge_group",
                 target_id=group_id, details={"name": name}, request=request)
    await db.commit()
    return {"deleted": True}


@router.put("/knowledge-groups/{group_id}/members")
async def set_knowledge_group_members(
    group_id: UUID,
    body: UserIds,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: Principal = Depends(get_current_admin_user),
):
    """Replace the group's members; each must belong to the organization."""
    org = tenant_of(user)
    group = await _group(db, org, group_id)
    wanted = await _members_of_organization(db, org, body.user_ids)
    current = set((await db.execute(
        select(GroupMember.user_id).where(GroupMember.group_id == group.id)
    )).scalars().all())
    added, removed = [u for u in wanted if u not in current], [u for u in current if u not in set(wanted)]
    if removed:
        await db.execute(delete(GroupMember).where(GroupMember.group_id == group.id,
                                                   GroupMember.user_id.in_(removed)))
    for user_id in added:
        db.add(GroupMember(group_id=group.id, user_id=user_id, organization_id=org, added_by=user.id))
    if added or removed:
        audit.record(db, Action.KNOWLEDGE_GROUP_MEMBERS_CHANGED, actor=user, target_type="knowledge_group",
                     target_id=group.id,
                     details={"added_users": [str(u) for u in added], "removed_users": [str(u) for u in removed]},
                     request=request)
        await db.commit()
    return await _group_view(db, group)


# ── who reaches what ─────────────────────────────────────────────────────────

@router.get("/knowledge-bases/reach")
async def knowledge_reach(
    db: AsyncSession = Depends(get_db),
    user: Principal = Depends(get_current_admin_user),
):
    """Each member's groups and the bases they reach, by the rule search enforces.

    Roles that read documents (owners, administrators) reach every base; the
    rest reach the open bases and the bases granted to their groups.
    """
    org = tenant_of(user)
    await general_base(db, org)
    await db.commit()
    members = (await db.execute(
        select(OrganizationMembership.user_id, OrganizationMembership.role)
        .where(OrganizationMembership.organization_id == org)
    )).all()
    open_bases = sorted((await db.execute(
        select(KnowledgeBase.id).where(KnowledgeBase.organization_id == org,
                                       KnowledgeBase.open_to_organization.is_(True))
    )).scalars().all(), key=str)
    groups_of: dict[UUID, list[UUID]] = {}
    for user_id, group_id in (await db.execute(
        select(GroupMember.user_id, GroupMember.group_id).where(GroupMember.organization_id == org)
    )).all():
        groups_of.setdefault(user_id, []).append(group_id)
    bases_of_group: dict[UUID, list[UUID]] = {}
    for base_id, group_id in (await db.execute(
        select(KnowledgeBaseGrant.knowledge_base_id, KnowledgeBaseGrant.group_id)
        .where(KnowledgeBaseGrant.organization_id == org)
    )).all():
        bases_of_group.setdefault(group_id, []).append(base_id)

    items = []
    for user_id, role in members:
        groups = sorted(groups_of.get(user_id, []), key=str)
        every = "documents.read" in permissions_for(role)
        reached = set(open_bases)
        for group_id in groups:
            reached.update(bases_of_group.get(group_id, []))
        items.append({
            "user_id": str(user_id),
            "group_ids": [str(g) for g in groups],
            "all_bases": every,
            "knowledge_base_ids": None if every else sorted(str(b) for b in reached),
        })
    return {"items": items}


# ── documents ────────────────────────────────────────────────────────────────

@router.put("/documents/{document_id}/knowledge-base")
async def move_document(
    document_id: UUID,
    body: DocumentMove,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: Principal = Depends(get_current_admin_user),
):
    """Move a document to another base of the organization; who can read it changes at once."""
    org = tenant_of(user)
    document = (await db.execute(
        select(Document).where(Document.id == document_id, Document.organization_id == org)
    )).scalar_one_or_none()
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    target = await _base(db, org, body.knowledge_base_id)
    previous = document.knowledge_base_id
    if previous != target.id:
        document.knowledge_base_id = target.id
        audit.record(db, Action.DOCUMENT_MOVED, actor=user, target_type="document", target_id=document.id,
                     details={"filename": document.filename, "from_knowledge_base_id": str(previous),
                              "to_knowledge_base_id": str(target.id)},
                     request=request)
        await db.commit()
    return {"document_id": str(document.id), "knowledge_base_id": str(target.id)}


@router.post("/documents/knowledge-base/move")
async def move_documents(
    body: DocumentsMove,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: Principal = Depends(get_current_admin_user),
):
    """Move several documents to one base; all of them or none.

    Any id that is not a document of the organization refuses the whole
    request (404), so a mixed list never half-applies.
    """
    org = tenant_of(user)
    wanted = list(dict.fromkeys(body.document_ids))
    documents = (await db.execute(
        select(Document).where(Document.organization_id == org, Document.id.in_(wanted))
    )).scalars().all()
    if len(documents) != len(wanted):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    target = await _base(db, org, body.knowledge_base_id)
    moved = 0
    for document in documents:
        if document.knowledge_base_id == target.id:
            continue
        audit.record(db, Action.DOCUMENT_MOVED, actor=user, target_type="document", target_id=document.id,
                     details={"filename": document.filename,
                              "from_knowledge_base_id": str(document.knowledge_base_id),
                              "to_knowledge_base_id": str(target.id)},
                     request=request)
        document.knowledge_base_id = target.id
        moved += 1
    if moved:
        await db.commit()
    return {"moved": moved, "knowledge_base_id": str(target.id)}
