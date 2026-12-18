"""Where an organization's files live on disk.

Every stored file sits under its organization's own folder, so deleting or
exporting an organization is a matter of one folder each:

    <upload_dir>/<organization_id>/<document_id>/source<ext>   documents
    <upload_dir>/<organization_id>/.incoming/                  uploads being hashed
    <upload_dir>/branding/<organization_id>/<name>             logos and images (public)
    <data_dir>/exports/<organization_id>-<random>.zip          exports being sent

Files stored before 6g.2 used ``<upload_dir>/<user_id>/<name>`` for
documents and ``<upload_dir>/branding/<organization_id>_<name>`` for logos.
A document row records its file's full path and a customization row its
logo URLs, so both layouts are read without any switch;
``scripts/move_tenant_files.py`` moves old files into the new layout.
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any, Optional
from uuid import UUID

from app.core.config import settings

BRANDING_URL_PREFIX = "/uploads/branding/"
# A logo URL: a flat legacy name, or one inside an organization's folder.
BRANDING_URL = re.compile(
    r"^/uploads/branding/(?:(?P<org>[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/)?"
    r"(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)$"
)
INCOMING = ".incoming"


def _org(organization_id: Any) -> str:
    return str(UUID(str(organization_id)))


def uploads_root() -> Path:
    return Path(settings.upload_dir)


def data_root() -> Path:
    return uploads_root().parent


def branding_root() -> Path:
    return uploads_root() / "branding"


def exports_root() -> Path:
    return data_root() / "exports"


def organization_dir(organization_id: Any) -> Path:
    return uploads_root() / _org(organization_id)


def incoming_dir(organization_id: Any) -> Path:
    return organization_dir(organization_id) / INCOMING


def document_dir(organization_id: Any, document_id: Any) -> Path:
    return organization_dir(organization_id) / str(UUID(str(document_id)))


def document_file(organization_id: Any, document_id: Any, filename: str) -> Path:
    """Where a document's file belongs: its own folder, named by type only.

    The original name stays on the row; on disk a customer's file name
    carries nothing that could escape its folder.
    """
    ext = Path(filename or "").suffix.lower()
    if not re.fullmatch(r"\.[a-z0-9]{1,10}", ext):
        ext = ""
    return document_dir(organization_id, document_id) / f"source{ext}"


def is_in_layout(path: Path | str, organization_id: Any, document_id: Any) -> bool:
    """True when a document's stored path is already inside its own folder."""
    return Path(path).resolve().parent == document_dir(organization_id, document_id).resolve()


def is_inside_uploads(path: Path | str) -> bool:
    root = uploads_root().resolve()
    return root in Path(path).resolve().parents


def branding_dir(organization_id: Any) -> Path:
    return branding_root() / _org(organization_id)


def branding_url(organization_id: Any, name: str) -> str:
    return f"{BRANDING_URL_PREFIX}{_org(organization_id)}/{name}"


def branding_file(url: Optional[str], organization_id: Any) -> Optional[Path]:
    """The file behind one of this organization's logo URLs, or None.

    A URL is only resolved when it belongs to the organization: its own
    folder, or a legacy flat name the organization's id starts. Anything
    else, including another organization's logo, is never touched.
    """
    match = BRANDING_URL.match(url or "")
    if not match:
        return None
    org, name = match.group("org"), match.group("name")
    own = _org(organization_id)
    if org:
        return branding_root() / org / name if org == own else None
    return branding_root() / name if name.startswith(f"{own}_") else None


def branding_urls(customization: Any) -> list[str]:
    """Every logo and image URL an organization's branding points at (no repeats)."""
    if customization is None:
        return []
    theme = (customization.custom_settings or {}).get("theme") or {}
    urls = [customization.logo_url, customization.logo_dark_url, customization.favicon_url,
            (theme.get("sign_in") or {}).get("image_url")]
    return list(dict.fromkeys(url for url in urls if url))


def legacy_branding_files(organization_id: Any) -> list[Path]:
    """Logos stored flat before 6g.2, found by the organization id that starts their name."""
    root = branding_root()
    if not root.is_dir():
        return []
    return sorted(p for p in root.glob(f"{_org(organization_id)}_*") if p.is_file())


def export_files(organization_id: Any) -> list[Path]:
    root = exports_root()
    if not root.is_dir():
        return []
    return sorted(root.glob(f"{_org(organization_id)}-*.zip"))


def remove_file(path: Path | str) -> bool:
    """Delete a stored file and the folders it leaves empty, up to the upload root."""
    path = Path(path)
    removed = False
    try:
        if path.is_file():
            path.unlink()
            removed = True
    except OSError:
        return False
    prune_empty_parents(path.parent)
    return removed


def prune_empty_parents(folder: Path) -> None:
    """Remove emptied folders upwards, stopping at a root or an organization's incoming folder.

    The incoming folder stays even when empty: another upload may have just
    created it and be about to write into it.
    """
    roots = {uploads_root().resolve(), branding_root().resolve(), exports_root().resolve()}
    try:
        folder = folder.resolve()
        while (folder not in roots and folder.name != INCOMING
               and uploads_root().resolve() in folder.parents and folder.is_dir()):
            folder.rmdir()  # only succeeds when empty
            folder = folder.parent
    except OSError:
        pass


def prune_stale(max_age_seconds: int = 86_400) -> int:
    """Remove half-finished uploads and exports a crash left behind."""
    cutoff = time.time() - max_age_seconds
    removed = 0
    candidates = list(uploads_root().glob(f"*/{INCOMING}/*")) if uploads_root().is_dir() else []
    candidates += list(exports_root().glob("*.zip")) if exports_root().is_dir() else []
    for path in candidates:
        try:
            if path.is_file() and path.stat().st_mtime < cutoff:
                path.unlink()
                removed += 1
        except OSError:
            continue
    return removed


__all__ = [
    "BRANDING_URL", "BRANDING_URL_PREFIX", "branding_dir", "branding_urls", "branding_file", "branding_root", "branding_url",
    "data_root", "document_dir", "document_file", "export_files", "exports_root", "incoming_dir",
    "is_in_layout", "is_inside_uploads", "legacy_branding_files", "organization_dir", "prune_empty_parents", "prune_stale",
    "remove_file", "uploads_root",
]
