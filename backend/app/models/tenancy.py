"""Organization memberships, invitations and the audit log."""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import Boolean, CheckConstraint, Column, DateTime, ForeignKey, Index, String, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.db.session import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class OrganizationMembership(Base):
    """A person's place in one organization: the role they hold there.

    One account may belong to several organizations, with a different role in
    each. A request acts in exactly one of them (the organization named in its
    access token), and only while the membership is usable: active, not past
    ``access_until``, in an active organization, for an active account.

    ``is_active`` is per organization: an administrator deactivating someone
    affects only their own organization. ``access_until`` is an optional end
    date the owner or an administrator sets (a contractor, say); after it the
    membership stops working on its own and can be extended.

    No row-level security: a person's memberships span organizations (the
    organization switcher lists them), so every query names the user or the
    organization explicitly.
    """

    __tablename__ = "organization_memberships"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    organization_id = Column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    role = Column(String(20), nullable=False, default="user")
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    access_until = Column(DateTime(timezone=True), nullable=True)
    invited_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now(),
                        onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint("organization_id", "user_id", name="uq_org_memberships_org_user"),
        CheckConstraint("role IN ('org_admin', 'admin', 'user')", name="ck_org_memberships_role"),
        Index("ix_org_memberships_user", "user_id"),
    )

    def usable(self, now: datetime | None = None) -> bool:
        """Active and not past its end date. The organization and the account are checked by the caller."""
        now = now or _utcnow()
        return bool(self.is_active) and (self.access_until is None or self.access_until > now)


class OrganizationInvitation(Base):
    """A single-use invitation to join an organization with a given role.

    Only a SHA-256 of the token is stored; the token itself exists only in the
    invitation link, so a database read cannot be turned into account access.
    """

    __tablename__ = "organization_invitations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    organization_id = Column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    email = Column(String(255), nullable=False)
    role = Column(String(20), nullable=False, default="user")
    token_hash = Column(String(64), nullable=False, unique=True)
    invited_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=False)
    accepted_at = Column(DateTime(timezone=True), nullable=True)
    accepted_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    # The membership's end date once accepted (optional).
    access_until = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        # One open invitation per email per organization.
        Index(
            "uq_org_invitations_open_email",
            "organization_id", func.lower(email),
            unique=True,
            postgresql_where=text("accepted_at IS NULL AND revoked_at IS NULL"),
        ),
        Index("ix_org_invitations_org", "organization_id"),
    )

    @property
    def status(self) -> str:
        if self.accepted_at:
            return "accepted"
        if self.revoked_at:
            return "revoked"
        if self.expires_at <= _utcnow():
            return "expired"
        return "pending"


class AuditEvent(Base):
    """Append-only record of a security-relevant action.

    A database trigger rejects UPDATE; rows leave only through the retention
    purge. ``organization_id`` is null for platform events (something Novera
    staff did, a staff sign-in, a login for an unknown email); those form the
    platform audit log. A staff action that affects an organization is
    recorded twice: once in the platform log and once in that organization's
    own log, so the customer sees it too.
    """

    __tablename__ = "audit_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())
    organization_id = Column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True
    )
    actor_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # Snapshot: the log must stay readable after the user is deleted.
    actor_email = Column(String(255), nullable=True)
    actor_role = Column(String(20), nullable=True)
    action = Column(String(64), nullable=False)
    outcome = Column(String(16), nullable=False, default="success", server_default="success")
    target_type = Column(String(32), nullable=True)
    target_id = Column(String(64), nullable=True)
    ip_address = Column(String(45), nullable=True)
    user_agent = Column(String(255), nullable=True)
    request_id = Column(String(64), nullable=True)
    details = Column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    # Platform events (``organization_id`` null) name the organization they
    # concern here. No foreign key on purpose: the platform's record of what
    # it did to an organization outlives the organization.
    subject_organization_id = Column(UUID(as_uuid=True), nullable=True)

    __table_args__ = (
        Index("ix_audit_events_org_time", "organization_id", "created_at"),
        Index("ix_audit_events_subject_org_time", "subject_organization_id", "created_at"),
        Index("ix_audit_events_action_time", "action", "created_at"),
        Index("ix_audit_events_actor", "actor_user_id"),
    )
