"""The production inventory script: right counts, no names, no writes."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import text

from app.db.session import engine

from tests.direct_db import direct_session
from scripts import tenancy_inventory
from tests import canary


@pytest.fixture
async def world(tmp_path):
    await engine.dispose()
    try:
        async with direct_session() as db:
            await db.execute(text("SELECT 1 FROM eval_cases LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"PostgreSQL with migrations not available: {type(exc).__name__}")
    w = await canary.build_world(tmp_path)
    try:
        yield w
    finally:
        await canary.destroy_world(w)
        await engine.dispose()


async def test_counts_each_organization_without_naming_it(world, tmp_path):
    report = await tenancy_inventory.run(show_names=False, upload_dir=str(tmp_path))
    birch = report["per_organization"][str(world.birch.org.id)]
    assert birch["people"] == 2 and birch["people_by_role"] == {"org_admin": 1, "user": 1}
    assert birch["documents"] == 1 and birch["chunks"] == 1 and birch["messages"] == 2
    assert birch["answer_keys"] == 1 and birch["answer_key_cases"] == 1 and birch["open_invitations"] == 1
    assert report["per_organization"][str(world.cobalt.org.id)]["suspended"] is True
    # Platform accounts belong to no organization.
    platform_homes = report["platform_accounts_by_home_org"]
    assert platform_homes.get("none", 0) >= 1
    assert not set(platform_homes) & {str(t.org.id) for t in world.tenants}
    # The upload folder holds exactly the canary documents' files, and each is referenced.
    assert report["files"]["files_on_disk"] == 3
    assert report["files"]["files_no_document_points_to"] == 0

    dumped = json.dumps(report, default=str)
    for tenant in world.tenants:
        for secret in (tenant.marker, tenant.email_domain, tenant.org.name):
            assert secret not in dumped


async def test_names_appear_only_when_asked(world, tmp_path):
    report = await tenancy_inventory.run(show_names=True, upload_dir=str(tmp_path))
    assert report["per_organization"][str(world.acme.org.id)]["name"] == world.acme.org.name


async def test_a_mismatched_row_is_reported(world, tmp_path):
    async with direct_session() as db:
        # A Birch conversation owned by someone who is not a Birch member: the
        # kind of row a migration must not strand.
        await db.execute(text("UPDATE conversations SET user_id = :u WHERE id = :c"),
                         {"u": world.acme.owner.id, "c": world.birch.conversation.id})
        await db.commit()
    report = await tenancy_inventory.run(show_names=False, upload_dir=str(tmp_path))
    assert report["consistency_checks"]["conversations_owned_by_someone_not_a_member"] >= 1


async def test_its_transaction_cannot_write(world, tmp_path, monkeypatch):
    # Slip a write into the script's own checks: the database must refuse it.
    sneaky = dict(tenancy_inventory.CONSISTENCY_CHECKS)
    sneaky["a_write"] = "UPDATE organizations SET display_name = 'changed' WHERE id = '%s' RETURNING 1" % world.acme.org.id
    monkeypatch.setattr(tenancy_inventory, "CONSISTENCY_CHECKS", sneaky)
    with pytest.raises(Exception, match="read-only"):
        await tenancy_inventory.run(show_names=False, upload_dir=str(tmp_path))
    async with direct_session() as db:
        name = (await db.execute(text("SELECT display_name FROM organizations WHERE id = :id"),
                                 {"id": world.acme.org.id})).scalar_one()
    assert name == world.acme.org.display_name


async def test_an_older_schema_is_reported_not_fatal(world, tmp_path, monkeypatch):
    # Production can be a release behind: a table this code knows may not exist there yet.
    older = dict(tenancy_inventory.CONSISTENCY_CHECKS)
    older["needs_a_future_table"] = "SELECT count(*) FROM table_from_a_later_release"
    monkeypatch.setattr(tenancy_inventory, "CONSISTENCY_CHECKS", older)
    monkeypatch.setattr(tenancy_inventory, "TABLES", [*tenancy_inventory.TABLES, "table_from_a_later_release"])
    report = await tenancy_inventory.run(show_names=False, upload_dir=str(tmp_path))
    assert set(report["not_applicable"]) == {"needs_a_future_table", "table:table_from_a_later_release"}
    assert "needs_a_future_table" not in report["consistency_checks"]
    assert report["per_organization"][str(world.birch.org.id)]["documents"] == 1
