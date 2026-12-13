"""Knowledge-base rows for tests that insert documents directly.

Every document belongs to a knowledge base of its own organization. The app
creates an organization's General base on first use; tests that build rows
by hand add it themselves, in the same session as the organization.
"""
from __future__ import annotations

from uuid import UUID, uuid4

from app.models.knowledge import DEFAULT_BASE_NAME, KnowledgeBase


def general_base_row(organization_id: UUID) -> KnowledgeBase:
    return KnowledgeBase(id=uuid4(), organization_id=organization_id, name=DEFAULT_BASE_NAME,
                         is_default=True, open_to_organization=True)


async def general_base_id(db, organization_id: UUID) -> UUID:
    """The organization's General base, created if it has none yet."""
    from app.services.knowledge.access import general_base

    return (await general_base(db, organization_id)).id


__all__ = ["general_base_id", "general_base_row"]
