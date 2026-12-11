"""Novera's own staff: which platform roles each platform account holds."""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID

from app.db.session import Base

# Kept in step with app.core.permissions.PLATFORM_ROLE_PERMISSIONS (a test checks it).
PLATFORM_ROLE_NAMES = ("platform_owner", "platform_operator", "platform_support", "platform_auditor")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class PlatformRoleAssignment(Base):
    """One platform role held by one platform account.

    Only accounts whose ``users.role`` is ``platform`` may hold rows here
    (enforced where roles are granted, ``app.services.platform.staff``).
    """

    __tablename__ = "platform_role_assignments"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String(32), nullable=False)
    granted_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    granted_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("user_id", "role", name="uq_platform_role_assignments_user_role"),
        CheckConstraint(
            "role IN ('platform_owner', 'platform_operator', 'platform_support', 'platform_auditor')",
            name="ck_platform_role_assignments_role",
        ),
    )
