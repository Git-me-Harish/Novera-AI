"""Knowledge bases, groups and who may read which base.

Every document belongs to exactly one knowledge base of its organization.
Each organization has one default base, "General", open to everyone in it.
Any other base is open to the whole organization, or only to the groups
granted access to it (deny by default). Owners and administrators reach
every base; groups restrict members (``app.services.knowledge.access``).

Composite foreign keys keep every link inside one organization: a document,
a grant or a group member can only point at a base, group or membership of
its own organization.
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID

from app.db.session import Base

DEFAULT_BASE_NAME = "General"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class KnowledgeBase(Base):
    """A set of documents read by the same people."""

    __tablename__ = "knowledge_bases"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    organization_id = Column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
                             nullable=False)
    name = Column(String(120), nullable=False)
    description = Column(Text, nullable=True)
    # The organization's "General" base: open to everyone, never deleted.
    is_default = Column(Boolean, nullable=False, default=False, server_default="false")
    # Open to everyone in the organization; otherwise only to granted groups.
    open_to_organization = Column(Boolean, nullable=False, default=False, server_default="false")
    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now(),
                        onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_knowledge_bases_id_organization"),
        Index("uq_knowledge_bases_org_name", "organization_id", func.lower(name), unique=True),
        Index("uq_knowledge_bases_one_default", "organization_id", unique=True,
              postgresql_where=text("is_default")),
        CheckConstraint("NOT is_default OR open_to_organization", name="ck_knowledge_bases_default_is_open"),
    )


class Group(Base):
    """People in one organization who read the same restricted bases."""

    __tablename__ = "knowledge_groups"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    organization_id = Column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
                             nullable=False)
    name = Column(String(120), nullable=False)
    description = Column(Text, nullable=True)
    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now(),
                        onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_knowledge_groups_id_organization"),
        Index("uq_knowledge_groups_org_name", "organization_id", func.lower(name), unique=True),
    )


class GroupMember(Base):
    """A member of the organization in a group. Ends with their membership."""

    __tablename__ = "knowledge_group_members"

    group_id = Column(UUID(as_uuid=True), primary_key=True)
    user_id = Column(UUID(as_uuid=True), primary_key=True)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    added_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())

    __table_args__ = (
        ForeignKeyConstraint(["group_id", "organization_id"],
                             ["knowledge_groups.id", "knowledge_groups.organization_id"],
                             ondelete="CASCADE", name="fk_group_members_group_same_organization"),
        ForeignKeyConstraint(["organization_id", "user_id"],
                             ["organization_memberships.organization_id", "organization_memberships.user_id"],
                             ondelete="CASCADE", name="fk_group_members_membership"),
        Index("ix_knowledge_group_members_user", "organization_id", "user_id"),
    )


class KnowledgeBaseGrant(Base):
    """A group allowed to read a base that is not open to the whole organization."""

    __tablename__ = "knowledge_base_grants"

    knowledge_base_id = Column(UUID(as_uuid=True), primary_key=True)
    group_id = Column(UUID(as_uuid=True), primary_key=True)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    granted_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())

    __table_args__ = (
        ForeignKeyConstraint(["knowledge_base_id", "organization_id"],
                             ["knowledge_bases.id", "knowledge_bases.organization_id"],
                             ondelete="CASCADE", name="fk_base_grants_base_same_organization"),
        ForeignKeyConstraint(["group_id", "organization_id"],
                             ["knowledge_groups.id", "knowledge_groups.organization_id"],
                             ondelete="CASCADE", name="fk_base_grants_group_same_organization"),
        Index("ix_knowledge_base_grants_group", "group_id"),
    )


__all__ = ["DEFAULT_BASE_NAME", "KnowledgeBase", "Group", "GroupMember", "KnowledgeBaseGrant"]
