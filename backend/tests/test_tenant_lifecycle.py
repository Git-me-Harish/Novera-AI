"""Phase 6g.2: where an organization's files live, moving old files, deleting everything, exporting.

The deletion test is the stage's exit test: it fills a suspended canary
organization with data in every place the product keeps it (rows, edit
history, files in both layouts, logos, a stray export, Redis caches and
rate limits, queued, retrying and dead-lettered jobs), deletes it through
the platform API, then looks everywhere for its marker word, its email
domain and its id. Only the platform audit log's record of the deletion
may still name it.

Redis streams need a real Redis: set ``REDIS_URL`` (CI runs one). Without
it the stream part is skipped and the in-memory cache is checked instead.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import zipfile
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from loguru import logger
from sqlalchemy import select, text, update

from app.core.config import settings
from app.core.redis_manager import redis_manager
from app.db.row_security import system_session
from app.models.customization import OrganizationCustomization
from app.models.document import ChunkEditHistory, Document
from app.models.organization import Organization
from app.models.tenancy import AuditEvent
from app.services import storage
from app.services.tenancy import erasure
from tests import canary
from tests.canary import bearer
from tests.test_tenant_isolation import http, world  # noqa: F401  (fixtures)

API = "/api/v1"
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32


@pytest.fixture
def uploads(tmp_path, monkeypatch):
    root = tmp_path / "data" / "uploads"
    root.mkdir(parents=True)
    monkeypatch.setattr(settings, "upload_dir", str(root))
    return root


@pytest.fixture
async def live_redis():
    """A real Redis when REDIS_URL is set; the in-memory fallback otherwise."""
    url = os.environ.get("REDIS_URL")
    if url:
        await redis_manager.init(url)
    try:
        yield redis_manager.is_redis_active
    finally:
        if redis_manager.is_redis_active:
            await redis_manager.close()
            redis_manager._client = None
            redis_manager._use_fallback = True


@pytest.fixture
def no_queue(monkeypatch):
    from app.services.document_processing.job_queue import document_job_queue

    async def enqueue(*_args, **_kwargs):
        return "test"

    monkeypatch.setattr(document_job_queue, "enqueue", enqueue)


async def _row(model, **where):
    async with system_session("test: read a row") as db:
        query = select(model)
        for name, value in where.items():
            query = query.where(getattr(model, name) == value)
        return (await db.execute(query)).scalar_one_or_none()


# ── layout ──────────────────────────────────────────────────────────────────

def test_logo_urls_resolve_only_to_the_organizations_own_files(uploads):
    own, other = uuid4(), uuid4()
    branding = uploads / "branding"
    assert storage.branding_file(f"/uploads/branding/{own}/light_1.png", own) == branding / str(own) / "light_1.png"
    assert storage.branding_file(f"/uploads/branding/{own}_light_1.png", own) == branding / f"{own}_light_1.png"
    for url in (f"/uploads/branding/{other}/light_1.png", f"/uploads/branding/{other}_light_1.png",
                f"/uploads/branding/{own}/../{other}/x.png", "/uploads/branding/../secrets.env",
                f"/uploads/branding/{own}/.hidden", "https://evil.example/logo.png", None, ""):
        assert storage.branding_file(url, own) is None, url


def test_a_document_file_name_cannot_leave_its_folder(uploads):
    org, doc = uuid4(), uuid4()
    folder = uploads / str(org) / str(doc)
    assert storage.document_file(org, doc, "Board Minutes.PDF") == folder / "source.pdf"
    assert storage.document_file(org, doc, "../../etc/passwd") == folder / "source"
    assert storage.document_file(org, doc, "notes.t/xt") == folder / "source"
    assert storage.is_in_layout(folder / "source.pdf", org, doc)
    assert not storage.is_in_layout(uploads / str(uuid4()) / "old.pdf", org, doc)


async def test_upload_goes_to_its_documents_folder_and_delete_removes_it(world, http, uploads, no_queue):
    acme = world.acme
    body = b"Quarterly travel policy, version two."
    response = await http.post(f"{API}/documents/upload", headers=bearer(acme.owner), params={"doc_type": "policy"},
                               files={"file": ("Travel Policy.txt", io.BytesIO(body), "text/plain")})
    assert response.status_code == 200, response.text
    document_id = response.json()["document_id"]
    expected = uploads / str(acme.org.id) / document_id / "source.txt"
    assert expected.read_bytes() == body
    assert (await _row(Document, id=document_id)).file_path == str(expected)
    assert not list((uploads / str(acme.org.id)).glob(".incoming/*")), "no half-finished upload is left"

    again = await http.post(f"{API}/documents/upload", headers=bearer(acme.owner), params={"doc_type": "policy"},
                            files={"file": ("copy.txt", io.BytesIO(body), "text/plain")})
    assert again.json()["status"] == "duplicate"
    assert sorted(p.name for p in (uploads / str(acme.org.id)).iterdir()) == [".incoming", document_id]

    async with system_session("test: an edit to one of its chunks") as db:
        db.add(ChunkEditHistory(id=uuid4(), chunk_id=uuid4(), document_id=document_id,
                                old_content="before", new_content="after", edited_by=acme.owner.id))
        await db.commit()
    deleted = await http.delete(f"{API}/documents/{document_id}", headers=bearer(acme.owner))
    assert deleted.status_code == 200, deleted.text
    assert not expected.parent.exists(), "the document's folder goes with it"
    assert await _row(ChunkEditHistory, document_id=document_id) is None, "and so does its edit history"


async def test_logos_live_in_the_organizations_folder(world, http, uploads):
    acme, birch = world.acme, world.birch
    uploaded = await http.post(f"{API}/admin/customization/logo", headers=bearer(acme.owner),
                               params={"logo_type": "light"}, files={"file": ("logo.png", io.BytesIO(PNG), "image/png")})
    assert uploaded.status_code == 200, uploaded.text
    url = uploaded.json()["url"]
    assert url.startswith(f"/uploads/branding/{acme.org.id}/")
    stored = storage.branding_file(url, acme.org.id)
    assert stored.read_bytes() == PNG

    # A theme may only show the organization's own image on its sign-in page.
    from tests.test_theme import _theme

    foreign = f"/uploads/branding/{birch.org.id}/sign_in_1.png"
    refused = await http.put(f"{API}/admin/customization", headers=bearer(acme.owner),
                             json={"custom_settings": {"theme": _theme(sign_in={"image_url": foreign})}})
    assert refused.status_code == 422, refused.text

    removed = await http.delete(f"{API}/admin/customization/logo", headers=bearer(acme.owner),
                                params={"logo_type": "light"})
    assert removed.status_code == 200 and not stored.exists()


# ── moving old files ─────────────────────────────────────────────────────────

async def test_old_files_move_in_two_checked_steps(world, uploads, capsys):
    from scripts import move_tenant_files as move

    acme = world.acme
    org = acme.org.id
    legacy_dir = uploads / str(acme.owner.id)
    legacy_dir.mkdir()
    good, bad = legacy_dir / "20240101_aaaa.txt", legacy_dir / "20240101_bbbb.txt"
    good.write_bytes(b"good file")
    bad.write_bytes(b"changed after upload")
    logo = uploads / "branding" / f"{org}_light_20240101_cccc.png"
    logo.parent.mkdir(parents=True)
    logo.write_bytes(PNG)
    docs = {}
    async with system_session("test: legacy documents") as db:
        for name, path, file_hash in (("good", good, hashlib.sha256(b"good file").hexdigest()),
                                      ("bad", bad, hashlib.sha256(b"original").hexdigest())):
            doc = Document(id=uuid4(), organization_id=org, knowledge_base_id=acme.base.id,
                           filename=f"{name}.txt", original_filename=f"{name}.txt", file_path=str(path),
                           file_size_bytes=path.stat().st_size, file_hash=file_hash, doc_type="policy",
                           status="completed", uploaded_by=acme.owner.id)
            db.add(doc)
            docs[name] = doc.id
        db.add(OrganizationCustomization(id=uuid4(), organization_id=org, logo_url=f"/uploads/branding/{logo.name}",
                                         favicon_url=f"/uploads/branding/{logo.name}"))
        await db.commit()

    # Dry run: lists, changes nothing.
    assert await move.run("plan") == 0
    listed = capsys.readouterr().out
    assert str(docs["good"]) in listed and str(docs["bad"]) in listed and "logo" in listed
    assert f"cannot move document {acme.document.id}" in listed  # stored outside the upload folder
    assert good.exists() and (await _row(Document, id=docs["good"])).file_path == str(good)

    # Copy: the good file and the logo move; the changed file is refused and left alone.
    assert await move.run("copy") == 1
    moved_good = uploads / str(org) / str(docs["good"]) / "source.txt"
    assert moved_good.read_bytes() == b"good file" and good.exists(), "copy never deletes"
    assert (await _row(Document, id=docs["good"])).file_path == str(moved_good)
    assert (await _row(Document, id=docs["bad"])).file_path == str(bad)
    customization = await _row(OrganizationCustomization, organization_id=org)
    new_logo = f"/uploads/branding/{org}/light_20240101_cccc.png"
    assert customization.logo_url == new_logo and customization.favicon_url == new_logo
    assert storage.branding_file(new_logo, org).read_bytes() == PNG and logo.exists()

    # Cleanup refuses while the latest copy had a mismatch.
    with pytest.raises(SystemExit, match="mismatch"):
        await move.run("cleanup")
    assert good.exists() and logo.exists()

    # Once resolved, copy again moves the rest, and cleanup removes every old file.
    async with system_session("test: resolve the mismatch") as db:
        await db.execute(update(Document).where(Document.id == docs["bad"]).values(
            file_hash=hashlib.sha256(b"changed after upload").hexdigest()))
        await db.commit()
    capsys.readouterr()
    assert await move.run("copy") == 0
    assert await move.run("cleanup") == 0
    out = capsys.readouterr().out
    assert "removed 3 old file(s), kept 0" in out
    assert not good.exists() and not bad.exists() and not logo.exists()
    assert not legacy_dir.exists(), "the emptied legacy folder is pruned"
    assert (uploads / str(org) / str(docs["bad"]) / "source.txt").read_bytes() == b"changed after upload"
    assert await move.run("copy") == 0 and "moved 0" in capsys.readouterr().out, "a second run is a no-op"


# ── deleting an organization ─────────────────────────────────────────────────

def test_every_tenant_cache_key_is_under_a_swept_prefix():
    from app.services.embedding.embedding_service import embedding_service
    from app.services.generation import llm_service, starter_questions
    from app.services.generation.context_manager import ContextManager
    from app.services.tenancy import settings_version
    from app.services.tenancy.fairness import organization_slots

    org = uuid4()
    keys = [
        llm_service._cache_key(SimpleNamespace(labels=[], organization_id=org), None, [], 0.1, 10, False),
        embedding_service._query_cache_key("what is the policy", org),
        ContextManager._key(org, "conversation"),
        starter_questions._corpus_key(SimpleNamespace(organization_id=org, key=lambda: "scope"), [("d", 1)]),
        f"rl_sw:org:{org}:chat", f"rl_fw:org:{org}:upload:POST", f"org_day:{org}:chat:20261218",
        f"export:{org}:running", f"export:{org}:day:20261218",
        organization_slots.key(org), settings_version.key(org),
    ]
    prefixes = [p.rstrip("*") for p in erasure.key_patterns(org)]
    for key in keys:
        assert any(key.startswith(prefix) for prefix in prefixes), key
    source = Path("app/middleware/rate_limit.py").read_text(encoding="utf-8")
    assert 'f"org:{organization_id}:' in source and 'f"org_day:{organization_id}:' in source


async def _seed_everywhere(tenant, uploads: Path, live: bool) -> dict:
    """Put the tenant's marker in every place the product stores something."""
    org, marker = tenant.org.id, tenant.marker
    document_file = storage.document_file(org, tenant.document.id, "policy.txt")
    document_file.parent.mkdir(parents=True)
    document_file.write_text(f"{marker} policy text", encoding="utf-8")
    legacy_logo = storage.branding_root() / f"{org}_light_old.png"
    new_logo = storage.branding_dir(org) / "dark_new.png"
    new_logo.parent.mkdir(parents=True)
    for path in (legacy_logo, new_logo):
        path.write_bytes(PNG + marker.encode())
    stray_export = storage.exports_root() / f"{org}-leftover.zip"
    stray_export.parent.mkdir(parents=True, exist_ok=True)
    stray_export.write_bytes(marker.encode())
    async with system_session("test: seed everywhere") as db:
        await db.execute(update(Document).where(Document.id == tenant.document.id)
                         .values(file_path=str(document_file)))
        db.add(OrganizationCustomization(id=uuid4(), organization_id=org, app_name=f"App {marker}",
                                         logo_url=f"/uploads/branding/{legacy_logo.name}",
                                         logo_dark_url=storage.branding_url(org, new_logo.name)))
        db.add(ChunkEditHistory(id=uuid4(), chunk_id=tenant.chunk.id, document_id=tenant.document.id,
                                old_content=f"{marker} before", new_content=f"{marker} after",
                                edited_by=tenant.owner.id))
        await db.commit()
    for pattern in erasure.key_patterns(org):
        await redis_manager.set(pattern.replace("*", "seeded"), json.dumps({"text": marker}), ttl=600)
    if live:
        from app.services.document_processing import job_queue as q

        client = redis_manager._client
        await client.xadd(q.STREAM_KEY, {"document_id": str(tenant.document.id), "organization_id": str(org),
                                         "operation": "process", "attempt": "0"})
        await client.xadd(q.DEAD_LETTER_STREAM_KEY, {"document_id": str(tenant.document.id),
                                                     "organization_id": str(org), "error": f"failed on {marker}"})
        # A job on the organization's own stream (6h), waiting its turn.
        await q.add_job(client, {"document_id": str(tenant.document.id), "organization_id": str(org),
                                 "operation": "reprocess", "attempt": "0"})
        # A job queued before 6g.1 names only its document.
        await client.zadd(q.RETRY_ZSET_KEY, {json.dumps({"document_id": str(tenant.document.id),
                                                         "operation": "process", "attempt": "1"}): 9e12})
    return {"files": [document_file, legacy_logo, new_logo, stray_export]}


async def _database_mentions(needles: list[str]) -> dict[str, int]:
    found = {}
    async with system_session("test: scan every table") as db:
        tables = (await db.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' "
            "AND table_type = 'BASE TABLE' AND table_name <> 'alembic_version'"
        ))).scalars().all()
        for table in tables:
            clause = " OR ".join(f"t::text LIKE :n{i}" for i in range(len(needles)))
            params = {f"n{i}": f"%{needle}%" for i, needle in enumerate(needles)}
            if table == "audit_events":
                clause = f"({clause}) AND t.organization_id IS NOT NULL"  # the platform tombstone may stay
            count = (await db.execute(text(f'SELECT count(*) FROM "{table}" t WHERE {clause}'), params)).scalar_one()
            if count:
                found[table] = count
    return found


async def test_deleting_an_organization_leaves_nothing_behind(world, http, uploads, live_redis):
    cobalt, acme = world.cobalt, world.acme  # cobalt is suspended already
    org = str(cobalt.org.id)
    seeded = await _seed_everywhere(cobalt, uploads, live_redis)
    await redis_manager.set(f"ctx:{acme.org.id}:keep", acme.marker, ttl=600)

    captured: list[str] = []
    sink = logger.add(lambda message: captured.append(str(message)), level="DEBUG")
    try:
        done = await http.request("DELETE", f"{API}/platform/organizations/{org}", headers=bearer(world.platform),
                                  json={"confirm_name": cobalt.org.name})
    finally:
        logger.remove(sink)
    assert done.status_code == 200, done.text
    removed = done.json()["removed"]
    assert removed["residue"] == {"database_rows": 0, "tables": {}, "files": 0, "redis_keys": 0, "jobs": 0,
                                  "errors": []}, removed
    assert removed["files_removed"] >= len(seeded["files"])
    assert removed["redis_keys_removed"] >= len(erasure.TENANT_KEY_PATTERNS)
    if live_redis:
        assert removed["jobs_removed"] == 4

    needles = [cobalt.marker, cobalt.email_domain, org]
    assert await _database_mentions(needles) == {}, "no row anywhere may mention the deleted organization"
    tombstone = (await _row(AuditEvent, action="organization.deleted", target_id=org))
    assert tombstone.organization_id is None and str(tombstone.subject_organization_id) == org

    for path in seeded["files"]:
        assert not path.exists(), path
    for path in uploads.parent.rglob("*"):
        assert org not in str(path), path
        if path.is_file():
            assert cobalt.marker.encode() not in path.read_bytes(), path

    assert await redis_manager.matching(f"*{org}*") == []
    if live_redis:
        from app.services.document_processing import job_queue as q

        client = redis_manager._client
        for stream in (q.STREAM_KEY, q.DEAD_LETTER_STREAM_KEY):
            assert not [f for _, f in await client.xrange(stream) if org in json.dumps(f) or
                        cobalt.marker in json.dumps(f)]
        assert not [m for m in await client.zrange(q.RETRY_ZSET_KEY, 0, -1) if str(cobalt.document.id) in m]
        assert not await client.exists(q.organization_stream(org))
        assert not await client.sismember(q.ACTIVE_ORGANIZATIONS_KEY, org)

    logs = "\n".join(captured)
    assert cobalt.marker not in logs and cobalt.email_domain not in logs

    # Only cobalt went: the others' data and caches are untouched.
    assert await redis_manager.get(f"ctx:{acme.org.id}:keep") == acme.marker
    assert await _database_mentions([acme.marker])
    await redis_manager.delete(f"ctx:{acme.org.id}:keep")


# ── export ──────────────────────────────────────────────────────────────────

async def _export(http, user):
    return await http.post(f"{API}/organization/export", headers=bearer(user))


async def test_the_owner_exports_everything_and_nothing_else(world, http, uploads):
    acme = world.acme
    org = acme.org.id
    async with system_session("test: an AI key in settings") as db:
        await db.execute(update(Organization).where(Organization.id == org).values(
            settings={"ai": {"chat": {"api_key": "sk-NEVER-EXPORTED"}}}))
        await db.commit()

    response = await _export(http, acme.owner)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert "attachment" in response.headers["content-disposition"]
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    names = set(archive.namelist())
    assert {"README.txt", "manifest.json", "organization.json", "members.json", "knowledge.json",
            "documents.json", "conversations.jsonl", "answer_keys.json", "audit_log.jsonl"} <= names

    manifest = json.loads(archive.read("manifest.json"))
    assert manifest["organization_id"] == str(org) and manifest["exported_by"] == str(acme.owner.id)
    assert manifest["counts"]["documents"] == 1 and manifest["counts"]["members"] == 2
    assert manifest["counts"]["conversations"] == 1 and manifest["counts"]["answer_keys"] == 1
    for entry in manifest["files"]:
        assert hashlib.sha256(archive.read(entry["path"])).hexdigest() == entry["sha256"], entry["path"]

    documents = json.loads(archive.read("documents.json"))
    original = f"documents/{acme.document.id}/{acme.document.original_filename}"
    assert documents[0]["file"] == original and "file_path" not in documents[0]
    assert archive.read(original) == Path(acme.document.file_path).read_bytes()
    conversation = json.loads(archive.read("conversations.jsonl").splitlines()[0])
    assert [m["sequence"] for m in conversation["messages"]] == [1, 2]

    everything = b"".join(archive.read(name) for name in names).decode("utf-8", "replace")
    assert acme.marker in everything and acme.email_domain in everything
    for other in (world.birch, world.cobalt):
        assert other.marker not in everything and other.email_domain not in everything
    for secret in ("sk-NEVER-EXPORTED", "hashed_password", "token_hash", "$2b$", "\"embedding", "\"file_path"):
        assert secret not in everything, secret

    event = await _row(AuditEvent, organization_id=org, action="organization.exported")
    assert event is not None and event.actor_user_id == acme.owner.id
    assert storage.export_files(org) == [], "the archive is deleted once sent"
    assert await redis_manager.get(f"export:{org}:running") is None


async def test_only_the_owner_may_export_and_not_too_often(world, http, uploads):
    acme = world.acme
    assert (await _export(http, acme.member)).status_code == 403
    assert (await _export(http, world.platform)).status_code == 403
    assert (await _export(http, world.birch.owner)).status_code == 200  # their own, never acme's

    from app.core.permissions import SUPPORT_LEVEL_PERMISSIONS

    for level, permissions in SUPPORT_LEVEL_PERMISSIONS.items():
        assert "organization.export" not in permissions, level

    org = acme.org.id
    await redis_manager.set(f"export:{org}:running", "1", ttl=60)
    busy = await _export(http, acme.owner)
    assert busy.status_code == 429 and "already" in busy.json()["detail"]
    await redis_manager.delete(f"export:{org}:running")

    from app.api.endpoints.organization_data import EXPORTS_PER_DAY
    import time

    day = time.strftime("%Y%m%d", time.gmtime())
    await redis_manager.set(f"export:{org}:day:{day}", str(EXPORTS_PER_DAY), ttl=60)
    limited = await _export(http, acme.owner)
    assert limited.status_code == 429 and "a day" in limited.json()["detail"]
    assert await redis_manager.get(f"export:{org}:running") is None, "a refusal releases the lock"
    for pattern in erasure.key_patterns(org) + erasure.key_patterns(world.birch.org.id):
        await redis_manager.delete_matching(pattern)
