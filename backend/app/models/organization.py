from datetime import datetime, timezone
from uuid import uuid4
from sqlalchemy import Column, String, Boolean, DateTime, Integer, Index
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship

from app.db.session import Base



def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Organization(Base):
    __tablename__ = "organizations"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    name = Column(String(255), unique=True, nullable=False, index=True)
    slug = Column(String(255), unique=True, nullable=False, index=True)
    display_name = Column(String(255), nullable=False)
    description = Column(String(1000), nullable=True)
    
    is_active = Column(Boolean, default=True, nullable=False)
    # Lifecycle: a suspended organization keeps its data but nobody in it can
    # sign in or use the API until Novera's staff reactivate it.
    suspended_at = Column(DateTime(timezone=True), nullable=True)
    suspended_reason = Column(String(500), nullable=True)
    
    max_users = Column(Integer, nullable=True)
    max_documents = Column(Integer, nullable=True)
    max_storage_gb = Column(Integer, nullable=True)
    
    settings = Column(JSONB, nullable=False, default=dict)
    
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)
    created_by = Column(UUID(as_uuid=True), nullable=True)
    
    # Accounts created in this organization (legacy users.organization_id).
    # Deleting the organization never deletes them through the ORM: an
    # account may belong to other organizations (organization_memberships);
    # app.services.tenancy.lifecycle removes the ones left with none.
    users = relationship("User", back_populates="organization", foreign_keys="User.organization_id",
                         passive_deletes=True)
    documents = relationship("Document", back_populates="organization", cascade="all, delete-orphan")
    # The database deletes the branding row with the organization (ON DELETE
    # CASCADE); without passive_deletes the ORM would null its organization id.
    customization = relationship("OrganizationCustomization", back_populates="organization", uselist=False,
                                 passive_deletes=True)
    
    __table_args__ = (
        Index('idx_org_name_active', 'name', 'is_active'),
    )
    
    def __repr__(self):
        return f"<Organization(id={self.id}, name={self.name})>"
    
    def to_dict(self):
        return {
            "id": str(self.id),
            "name": self.name,
            "slug": self.slug,
            "display_name": self.display_name,
            "description": self.description,
            "is_active": self.is_active,
            "suspended_at": self.suspended_at.isoformat() if self.suspended_at else None,
            "suspended_reason": self.suspended_reason,
            "max_users": self.max_users,
            "max_documents": self.max_documents,
            "max_storage_gb": self.max_storage_gb,  # Changed from max_storage_mb
            "settings": self.settings,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }