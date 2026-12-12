"""Support access: Novera's staff inside an organization, only as its owner allows.

A member of staff asks for access to one organization, with a reason. One
of the organization's owners approves it (choosing the level and how long)
or denies it. While a grant is approved and unexpired, that staff member,
and only they, may open support sessions in that organization. The owner
can revoke it at any time; the staff member can give it up.

Break-glass grants are the exception: a platform owner opens one without
approval, for an emergency, with a written reason. They are view-only,
short, flagged everywhere, and every owner is told at once.

Rows are kept after a grant ends: together with the audit log they are the
record of who had access, when, and why.
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import Boolean, CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID

from app.db.session import Base

# Stored statuses. "expired" is not stored: an approved grant past its
# ``expires_at``, or a request nobody answered in time, reads as expired.
GRANT_STATUSES = ("pending", "approved", "denied", "revoked", "cancelled")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SupportGrant(Base):
    __tablename__ = "support_grants"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    organization_id = Column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    # The staff member the grant is for. Kept (null) if their account is deleted.
    requested_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    requested_by_email = Column(String(255), nullable=False)
    reason = Column(Text, nullable=False)
    # What staff asked for; the owner decides the level and duration.
    requested_level = Column(String(8), nullable=False)
    requested_hours = Column(Integer, nullable=False)
    status = Column(String(16), nullable=False, default="pending")
    level = Column(String(8), nullable=True)
    break_glass = Column(Boolean, nullable=False, default=False, server_default="false")

    decided_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_by_email = Column(String(255), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    ended_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    ended_by_email = Column(String(255), nullable=True)
    ended_at = Column(DateTime(timezone=True), nullable=True)
    last_session_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())

    __table_args__ = (
        CheckConstraint("status IN ('pending', 'approved', 'denied', 'revoked', 'cancelled')",
                        name="ck_support_grants_status"),
        CheckConstraint("requested_level IN ('view', 'edit')", name="ck_support_grants_requested_level"),
        CheckConstraint("level IS NULL OR level IN ('view', 'edit')", name="ck_support_grants_level"),
        # An approved grant always has its level and end time.
        CheckConstraint("status <> 'approved' OR (level IS NOT NULL AND expires_at IS NOT NULL)",
                        name="ck_support_grants_approved_complete"),
        CheckConstraint("NOT break_glass OR level = 'view'", name="ck_support_grants_break_glass_view"),
        Index("ix_support_grants_org_created", "organization_id", "created_at"),
        Index("ix_support_grants_requested_by", "requested_by"),
    )
