"""Three synthetic organizations for tenant-isolation tests.

    Acme    active; the organization whose people try to reach the others
    Birch   active; the target whose data must stay out of reach
    Cobalt  suspended; nobody in it may use anything

Every organization gets an owner, a member, its General knowledge base, a
restricted base granted to a group the member is in, a completed document
in General with one chunk, a conversation with messages, an answer key
with a case and an open invitation. Each one's text carries a marker word
found nowhere else (``canarybirch<tag>``), its people's emails share a
domain found nowhere else, and its chunk's embedding points in its own
direction (a different one-hot axis), so a leak shows up as a marker, a domain or a nearest
neighbour from the wrong organization.

The platform account is Novera staff: it belongs to no organization and
holds the platform owner role, the most a platform account can hold.

``snapshot(org_id)`` fingerprints every row an organization owns, so a test
can prove that an attempt changed nothing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

from sqlalchemy import text

from app.core.security import create_access_token, get_password_hash
from app.db.row_security import system_session
from app.models.conversation import Conversation, ConversationMessage
from app.models.document import Chunk, Document
from app.models.evaluation import EvalCase, EvalSet
from app.models.knowledge import DEFAULT_BASE_NAME, Group, GroupMember, KnowledgeBase, KnowledgeBaseGrant
from app.models.organization import Organization
from app.models.platform import PlatformRoleAssignment
from app.models.support import SupportGrant
from app.models.tenancy import OrganizationInvitation, OrganizationMembership
from app.models.usage import UsageDaily
from app.models.user import User

PASSWORD = "Canary-Tenant-Passw0rd!"
_HASH: str | None = None


def _password_hash() -> str:
    global _HASH  # bcrypt is slow on purpose; hash once per test run
    if _HASH is None:
        _HASH = get_password_hash(PASSWORD)
    return _HASH


def bearer(user: User, organization_id: UUID | None = None) -> dict:
    """An access token for ``user`` acting in ``organization_id`` (default: the organization they were created in)."""
    acting = organization_id or user.organization_id
    token = create_access_token(data={
        "sub": str(user.id), "email": user.email,
        "organization_id": str(acting) if acting else None,
    })
    return {"Authorization": f"Bearer {token}"}


def membership(user: User, org_id: UUID, role: str, **fields) -> OrganizationMembership:
    return OrganizationMembership(id=uuid4(), organization_id=org_id, user_id=user.id, role=role, **fields)


@dataclass
class Tenant:
    name: str
    org: Organization
    owner: User
    member: User
    base: KnowledgeBase
    restricted_base: KnowledgeBase
    group: Group
    document: Document
    chunk: Chunk
    conversation: Conversation
    eval_set: EvalSet
    case: EvalCase
    invitation: OrganizationInvitation
    marker: str
    email_domain: str
    axis: int
    ids: dict[str, UUID] = field(default_factory=dict)

    @property
    def leak_tokens(self) -> tuple[str, ...]:
        """Strings that may only ever appear in this organization's responses."""
        return (self.marker, self.email_domain)


def _user(org_id: UUID | None, role: str, domain: str, label: str) -> User:
    tag = uuid4().hex[:8]
    return User(id=uuid4(), email=f"{label}-{tag}@{domain}", username=f"{label}-{tag}",
                hashed_password=_password_hash(), organization_id=org_id, role=role,
                is_active=True, is_verified=True)


def embedding_for(axis: int) -> list[float]:
    from app.services.embedding.embedding_service import embedding_service

    vector = [0.0] * embedding_service.dimensions
    vector[axis] = 1.0
    return vector


def embedding_towards_everyone() -> list[float]:
    """Equally close (cosine 0.58) to every canary chunk: a search that forgets its filter finds them all."""
    from app.services.embedding.embedding_service import embedding_service

    vector = [0.0] * embedding_service.dimensions
    for axis in range(3):
        vector[axis] = 1.0
    return vector


def _tenant(name: str, tag: str, axis: int, files: Path, *, active: bool = True) -> tuple[Tenant, list]:
    from app.services.embedding.embedding_service import embedding_service

    marker = f"canary{name}{tag}"
    domain = f"{name}-{tag}.canary.invalid"
    org = Organization(id=uuid4(), name=f"canary-{name}-{tag}", slug=f"canary-{name}-{tag}",
                       display_name=f"Canary {name.title()}", is_active=active,
                       suspended_at=None if active else datetime.now(timezone.utc),
                       suspended_reason=None if active else "Canary: suspended on purpose")
    owner = _user(org.id, "org_admin", domain, "owner")
    member = _user(org.id, "user", domain, "member")
    body = f"The {marker} lending policy caps a first loan at 25,000 rupees."
    path = files / f"{marker}.txt"
    path.write_text(body, encoding="utf-8")
    base = KnowledgeBase(id=uuid4(), organization_id=org.id, name=DEFAULT_BASE_NAME,
                         is_default=True, open_to_organization=True)
    # A base only its group may read, and that group with the member in it.
    restricted_base = KnowledgeBase(id=uuid4(), organization_id=org.id, name=f"Restricted {marker}",
                                    is_default=False, open_to_organization=False)
    group = Group(id=uuid4(), organization_id=org.id, name=f"Group {marker}")
    document = Document(id=uuid4(), organization_id=org.id, knowledge_base_id=base.id, filename=f"{marker}.txt",
                        original_filename=f"{marker}.txt", file_path=str(path),
                        file_size_bytes=len(body), file_hash=uuid4().hex, doc_type="policy",
                        department="lending", status="completed", total_chunks=1, total_pages=1,
                        uploaded_by=owner.id)
    chunk = Chunk(id=uuid4(), document_id=document.id, organization_id=org.id, content=body, content_length=len(body),
                  token_count=16, chunk_type="text", page_numbers=[1], section_title="Loans",
                  position=0, chunk_index=0, embedding=embedding_for(axis),
                  embedding_provider=embedding_service.provider,
                  embedding_model=embedding_service.model_name,
                  embedding_dimensions=embedding_service.dimensions)
    conversation = Conversation(id=uuid4(), organization_id=org.id, user_id=member.id,
                                title=f"About {marker}", message_count=2)
    messages = [
        ConversationMessage(id=uuid4(), conversation_id=conversation.id, organization_id=org.id,
                            sequence=1, role="user", content=f"What does {marker} cap a first loan at?"),
        ConversationMessage(id=uuid4(), conversation_id=conversation.id, organization_id=org.id,
                            sequence=2, role="assistant", content=f"{marker}: 25,000 rupees."),
    ]
    eval_set = EvalSet(id=uuid4(), organization_id=org.id, name=f"Answer key {marker}", version=1,
                       status="draft", created_by=owner.id)
    case = EvalCase(id=uuid4(), set_id=eval_set.id, organization_id=org.id, key=f"C-{tag}",
                    category="fact", question=f"What does {marker} cap a first loan at?",
                    expected_answer="25,000 rupees", source_chunk_ids=[str(chunk.id)])
    invitation = OrganizationInvitation(id=uuid4(), organization_id=org.id,
                                        email=f"invitee-{tag}@{domain}", role="user",
                                        token_hash=uuid4().hex + uuid4().hex, invited_by=owner.id,
                                        expires_at=datetime.now(timezone.utc) + timedelta(days=7))
    grant = SupportGrant(id=uuid4(), organization_id=org.id, requested_by_email=f"support-{tag}@novera.test",
                         reason="Help with a failing upload", requested_level="view",
                         requested_hours=4, status="pending")
    # A day of metered usage, so isolation and deletion cover the meter too.
    usage = UsageDaily(organization_id=org.id, day=datetime.now(timezone.utc).date(), feature="answers",
                       model="test:canary", billed_to="platform", calls=3, prompt_tokens=300,
                       completion_tokens=90)
    tenant = Tenant(name=name, org=org, owner=owner, member=member, base=base,
                    restricted_base=restricted_base, group=group, document=document, chunk=chunk,
                    conversation=conversation, eval_set=eval_set, case=case, invitation=invitation,
                    marker=marker, email_domain=domain, axis=axis)
    tenant.ids = {
        "organization_id": org.id, "knowledge_base_id": restricted_base.id,
        "group_id": group.id, "document_id": document.id, "chunk_id": chunk.id,
        "conversation_id": conversation.id, "set_id": eval_set.id, "case_id": case.id,
        "invitation_id": invitation.id, "user_id": member.id, "grant_id": grant.id,
    }
    # Insert order follows the foreign keys.
    rows = [[org], [owner, member, base, restricted_base, group],
            [membership(owner, org.id, "org_admin"), membership(member, org.id, "user"),
             document, eval_set, conversation, invitation, grant, usage],
            [chunk, case, *messages,
             GroupMember(group_id=group.id, user_id=member.id, organization_id=org.id),
             KnowledgeBaseGrant(knowledge_base_id=restricted_base.id, group_id=group.id, organization_id=org.id)]]
    return tenant, rows


async def build_world(files: Path) -> SimpleNamespace:
    tag = uuid4().hex[:8]
    acme, acme_rows = _tenant("acme", tag, 0, files)
    birch, birch_rows = _tenant("birch", tag, 1, files)
    cobalt, cobalt_rows = _tenant("cobalt", tag, 2, files, active=False)
    platform = _user(None, "platform", f"platform-{tag}.canary.invalid", "platform")
    async with system_session("test: build the canary organizations") as db:
        for layer in range(4):
            for rows in (acme_rows, birch_rows, cobalt_rows):
                db.add_all(rows[layer])
            if layer == 1:
                db.add(platform)
                await db.flush()
                db.add(PlatformRoleAssignment(user_id=platform.id, role="platform_owner"))
            await db.flush()
        await db.commit()
    return SimpleNamespace(tag=tag, acme=acme, birch=birch, cobalt=cobalt, platform=platform,
                           tenants=(acme, birch, cobalt))


_BY_ORG = [
    "audit_events", "conversation_messages", "conversations", "eval_cases", "eval_sets",
    "organization_invitations", "organization_customizations", "response_cache_entries", "usage_daily",
]


async def destroy_world(world: SimpleNamespace) -> None:
    orgs = [str(t.org.id) for t in world.tenants]
    async with system_session("test: remove the canary organizations") as db:
        users = ("SELECT id FROM users WHERE organization_id = ANY(CAST(:orgs AS uuid[])) OR id IN "
                 "(SELECT user_id FROM organization_memberships WHERE organization_id = ANY(CAST(:orgs AS uuid[])))")
        docs = "SELECT id FROM documents WHERE organization_id = ANY(CAST(:orgs AS uuid[]))"
        for sql in (
            f"DELETE FROM refresh_tokens WHERE user_id IN ({users})",
            f"DELETE FROM password_reset_tokens WHERE user_id IN ({users})",
            f"DELETE FROM email_verification_tokens WHERE user_id IN ({users})",
            f"DELETE FROM audit_events WHERE actor_user_id IN ({users})",
            "DELETE FROM audit_events WHERE actor_user_id = :platform OR subject_organization_id = ANY(CAST(:orgs AS uuid[]))",
            *(f"DELETE FROM {table} WHERE organization_id = ANY(CAST(:orgs AS uuid[]))" for table in _BY_ORG),
            f"DELETE FROM chunk_edit_history WHERE document_id IN ({docs})",
            f"DELETE FROM chunks WHERE document_id IN ({docs})",
            "DELETE FROM documents WHERE organization_id = ANY(CAST(:orgs AS uuid[]))",
            f"DELETE FROM users WHERE id IN ({users})",
            "DELETE FROM organizations WHERE id = ANY(CAST(:orgs AS uuid[]))",
            "DELETE FROM users WHERE id = :platform",
        ):
            await db.execute(text(sql), {"orgs": orgs, "platform": str(world.platform.id)})
        await db.commit()


# Every table that holds an organization's data, and how its rows are found.
_OWNED = {
    "organizations": "id = :org",
    "organization_memberships": "organization_id = :org",
    "users": "id IN (SELECT user_id FROM organization_memberships WHERE organization_id = :org)",
    "documents": "organization_id = :org",
    "knowledge_bases": "organization_id = :org",
    "knowledge_groups": "organization_id = :org",
    "knowledge_group_members": "organization_id = :org",
    "knowledge_base_grants": "organization_id = :org",
    "chunks": "organization_id = :org",
    "chunk_edit_history": "document_id IN (SELECT id FROM documents WHERE organization_id = :org)",
    "conversations": "organization_id = :org",
    "conversation_messages": "organization_id = :org",
    "eval_sets": "organization_id = :org",
    "eval_cases": "organization_id = :org",
    "organization_invitations": "organization_id = :org",
    "organization_customizations": "organization_id = :org",
    "response_cache_entries": "organization_id = :org",
    "audit_events": "organization_id = :org",
    "support_grants": "organization_id = :org",
    "refresh_tokens": "user_id IN (SELECT user_id FROM organization_memberships WHERE organization_id = :org)",
    "password_reset_tokens": "user_id IN (SELECT user_id FROM organization_memberships WHERE organization_id = :org)",
}


async def snapshot(org_id: UUID) -> dict[str, str]:
    """A fingerprint of every row the organization owns, table by table."""
    result = {}
    async with system_session("test: fingerprint an organization's rows") as db:
        for table, where in _OWNED.items():
            result[table] = (await db.execute(
                text(f"SELECT count(*) || ':' || md5(coalesce(string_agg(t::text, '|' ORDER BY t::text), '')) "
                     f"FROM {table} t WHERE {where}"),
                {"org": org_id},
            )).scalar_one()
    return result


def leaked(body: str, tenant: Tenant) -> list[str]:
    lowered = body.lower()
    return [token for token in tenant.leak_tokens if token.lower() in lowered]
