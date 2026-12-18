"""Move files stored before 6g.2 into each organization's own folder.

    cd backend            # /app inside the production container
    python -m scripts.move_tenant_files            # dry run: lists what would move, changes nothing
    python -m scripts.move_tenant_files copy       # copies, checks every copy, then points the row at it
    python -m scripts.move_tenant_files cleanup    # deletes the old files, only after a clean copy

Old layout                                   New layout
    uploads/<user_id>/<name>                     uploads/<org_id>/<document_id>/source<ext>
    uploads/branding/<org_id>_<name>             uploads/branding/<org_id>/<name>

``copy`` never deletes anything. For each file it writes a copy next to the
new location, checks that the copy's SHA-256 matches the original (and,
for documents, the hash recorded at upload), renames it into place and only
then switches the row, and only if the row still points at the old file.
The app reads whatever the row says, so it serves the old file until the
switch and the new one after it; nothing is unavailable in between.

``cleanup`` refuses to run unless the latest ``copy`` reported zero
mismatches. It deletes an old file only when its row points at the new
one and the new file still has the recorded hash.

Every run writes a manifest to ``<data_dir>/file-moves/`` (ids and paths,
never file contents). Running ``copy`` again is safe: what has moved is
skipped. Exit status: 0 when clean, 1 when something needs attention.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import select, update
from sqlalchemy.orm.attributes import flag_modified

LOGO_FIELDS = ("logo_url", "logo_dark_url", "favicon_url")
SIGN_IN = "theme.sign_in.image_url"


@dataclass
class Item:
    kind: str                 # "document" or "logo"
    id: str                   # document id, or the customization's organization id for a logo
    organization_id: str
    old: str                  # stored path (document) or URL (logo)
    new: str
    source: str               # file on disk now
    target: str               # file on disk after the move
    fields: list[str] = field(default_factory=list)   # logo: which branding fields use this URL
    expected_sha256: Optional[str] = None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def manifest_dir() -> Path:
    from app.services import storage

    return storage.data_root() / "file-moves"


def _sign_in_url(customization: Any) -> Optional[str]:
    theme = (customization.custom_settings or {}).get("theme") or {}
    return (theme.get("sign_in") or {}).get("image_url")


async def plan() -> tuple[list[Item], list[dict]]:
    """Every stored file still in the old layout, and the ones that cannot be moved."""
    from app.db.row_security import system_session
    from app.models.customization import OrganizationCustomization
    from app.models.document import Document
    from app.services import storage

    items: list[Item] = []
    skipped: list[dict] = []
    async with system_session("6g.2 file move: list stored files") as db:
        documents = (await db.execute(select(
            Document.id, Document.organization_id, Document.file_path, Document.file_hash,
            Document.original_filename, Document.filename,
        ))).all()
        customizations = (await db.execute(select(OrganizationCustomization))).scalars().all()

    for doc_id, org_id, path, file_hash, original, filename in documents:
        if not path or storage.is_in_layout(path, org_id, doc_id):
            continue
        note = {"kind": "document", "id": str(doc_id), "organization_id": str(org_id), "old": path}
        if not storage.is_inside_uploads(path):
            skipped.append({**note, "reason": "outside the upload folder"})
            continue
        if not Path(path).is_file():
            skipped.append({**note, "reason": "file missing"})
            continue
        target = storage.document_file(org_id, doc_id, original or filename or path)
        items.append(Item("document", str(doc_id), str(org_id), path, str(target), path, str(target),
                          expected_sha256=file_hash))

    for customization in customizations:
        org_id = customization.organization_id
        by_url: dict[str, list[str]] = {}
        for name in LOGO_FIELDS:
            if getattr(customization, name):
                by_url.setdefault(getattr(customization, name), []).append(name)
        if _sign_in_url(customization):
            by_url.setdefault(_sign_in_url(customization), []).append(SIGN_IN)
        for url, fields in by_url.items():
            match = storage.BRANDING_URL.match(url)
            if not match or match.group("org"):
                continue  # already in the organization's folder, or not a stored logo
            source = storage.branding_file(url, org_id)
            note = {"kind": "logo", "id": str(org_id), "organization_id": str(org_id), "old": url}
            if source is None:
                skipped.append({**note, "reason": "not this organization's file"})
                continue
            if not source.is_file():
                skipped.append({**note, "reason": "file missing"})
                continue
            name = source.name.removeprefix(f"{org_id}_")
            items.append(Item("logo", str(org_id), str(org_id), url, storage.branding_url(org_id, name),
                              str(source), str(storage.branding_dir(org_id) / name), fields=fields))
    return items, skipped


async def _switch(item: Item) -> bool:
    """Point the row at the new location, only if it still points at the old one."""
    from app.db.row_security import system_session
    from app.models.customization import OrganizationCustomization
    from app.models.document import Document

    async with system_session(f"6g.2 file move: switch {item.kind} {item.id}") as db:
        if item.kind == "document":
            result = await db.execute(update(Document).where(
                Document.id == item.id, Document.file_path == item.old,
            ).values(file_path=item.new))
            await db.commit()
            return result.rowcount == 1
        customization = (await db.execute(select(OrganizationCustomization).where(
            OrganizationCustomization.organization_id == item.organization_id,
        ).with_for_update())).scalar_one_or_none()
        if customization is None:
            return False
        switched = False
        for name in item.fields:
            if name == SIGN_IN:
                if _sign_in_url(customization) == item.old:
                    settings = json.loads(json.dumps(customization.custom_settings))
                    settings["theme"]["sign_in"]["image_url"] = item.new
                    customization.custom_settings = settings
                    flag_modified(customization, "custom_settings")
                    switched = True
            elif getattr(customization, name) == item.old:
                setattr(customization, name, item.new)
                switched = True
        await db.commit()
        return switched


def _write(kind: str, body: dict) -> Path:
    folder = manifest_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{kind}-{_now()}.json"
    path.write_text(json.dumps(body, indent=2), encoding="utf-8")
    return path


async def copy() -> dict:
    items, skipped = await plan()
    report: dict[str, Any] = {"run": "copy", "started_at": _now(), "moved": [], "mismatches": [],
                              "changed": [], "skipped": skipped}
    for item in items:
        source, target = Path(item.source), Path(item.target)
        source_hash = _sha256(source)
        if item.expected_sha256 and source_hash != item.expected_sha256:
            report["mismatches"].append({**asdict(item), "reason": "file differs from the hash recorded at upload"})
            continue
        part = target.with_name(target.name + ".part")
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(source, "rb") as reader, open(part, "wb") as writer:
            for block in iter(lambda: reader.read(1 << 16), b""):
                writer.write(block)
            writer.flush()
            os.fsync(writer.fileno())
        if _sha256(part) != source_hash:
            part.unlink(missing_ok=True)
            report["mismatches"].append({**asdict(item), "reason": "copy does not match the original"})
            continue
        os.replace(part, target)
        if await _switch(item):
            report["moved"].append({**asdict(item), "sha256": source_hash})
        else:
            # The row changed meanwhile (deleted or replaced): the copy is not needed.
            target.unlink(missing_ok=True)
            report["changed"].append(asdict(item))
    report["finished_at"] = _now()
    report["manifest"] = str(_write("copy", report))
    return report


def _copy_manifests() -> list[Path]:
    folder = manifest_dir()
    return sorted(folder.glob("copy-*.json")) if folder.is_dir() else []


async def _still_points_at_new(entry: dict) -> bool:
    from app.db.row_security import system_session
    from app.models.customization import OrganizationCustomization
    from app.models.document import Document

    async with system_session(f"6g.2 file move: verify {entry['kind']} {entry['id']}") as db:
        if entry["kind"] == "document":
            path = (await db.execute(select(Document.file_path).where(Document.id == entry["id"]))).scalar_one_or_none()
            return path == entry["new"]
        # A logo's old file may go once no branding anywhere still names it.
        rows = (await db.execute(select(OrganizationCustomization))).scalars().all()
        in_use = {getattr(c, name) for c in rows for name in LOGO_FIELDS} | {_sign_in_url(c) for c in rows}
        return entry["old"] not in in_use


async def cleanup() -> dict:
    from app.services import storage

    manifests = _copy_manifests()
    if not manifests:
        raise SystemExit("No copy has run yet: run `copy` first")
    latest = json.loads(manifests[-1].read_text(encoding="utf-8"))
    if latest["mismatches"]:
        raise SystemExit(f"The latest copy reported {len(latest['mismatches'])} mismatch(es) "
                         f"({manifests[-1].name}); resolve them and run `copy` again before cleanup")
    report: dict[str, Any] = {"run": "cleanup", "started_at": _now(), "removed": [], "kept": []}
    for manifest in manifests:
        body = json.loads(manifest.read_text(encoding="utf-8"))
        if body.get("cleaned_at"):
            continue
        for entry in body["moved"]:
            new = Path(entry["target"])
            if not (new.is_file() and _sha256(new) == entry["sha256"]):
                report["kept"].append({**entry, "reason": "new file missing or changed"})
                continue
            if not await _still_points_at_new(entry):
                report["kept"].append({**entry, "reason": "row no longer points at the new file"})
                continue
            old = Path(entry["source"])
            if old.exists():
                storage.remove_file(old)
            report["removed"].append({"kind": entry["kind"], "id": entry["id"], "old": entry["source"]})
        body["cleaned_at"] = _now()
        manifest.write_text(json.dumps(body, indent=2), encoding="utf-8")
    report["finished_at"] = _now()
    report["manifest"] = str(_write("cleanup", report))
    return report


def _print_plan(items: list[Item], skipped: list[dict]) -> None:
    for item in items:
        print(f"would move {item.kind} {item.id} (organization {item.organization_id}): {item.old} -> {item.new}")
    for note in skipped:
        print(f"cannot move {note['kind']} {note['id']} (organization {note['organization_id']}): {note['reason']}")
    documents = sum(1 for i in items if i.kind == "document")
    print(f"\n{documents} document file(s) and {len(items) - documents} logo file(s) to move; "
          f"{len(skipped)} cannot be moved. Nothing was changed.")


async def run(step: str = "plan") -> int:
    """Run one step; returns the exit status."""
    if step == "plan":
        items, skipped = await plan()
        _print_plan(items, skipped)
        return 0
    if step == "copy":
        report = await copy()
        print(f"moved {len(report['moved'])}, mismatches {len(report['mismatches'])}, "
              f"changed meanwhile {len(report['changed'])}, cannot move {len(report['skipped'])}")
        for entry in report["mismatches"]:
            print(f"MISMATCH {entry['kind']} {entry['id']}: {entry['reason']}")
        print(f"manifest: {report['manifest']}")
        return 1 if report["mismatches"] else 0
    report = await cleanup()
    print(f"removed {len(report['removed'])} old file(s), kept {len(report['kept'])}")
    for entry in report["kept"]:
        print(f"KEPT {entry['kind']} {entry['id']}: {entry['reason']}")
    print(f"manifest: {report['manifest']}")
    return 1 if report["kept"] else 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("step", nargs="?", choices=("plan", "copy", "cleanup"), default="plan")
    return asyncio.run(run(parser.parse_args(argv).step))


if __name__ == "__main__":
    sys.exit(main())
