"""What an answer reveals depends on who reads it.

Administrators manage the document library and see where every statement
comes from: the passages, their documents and the [n] citation markers.
Members only use chat. They get the verified answer itself, without the
document names, page numbers or passage text behind it, so the library stays
visible to administrators only. The grounding verdict is kept (it says the
answer was checked) but without the per-source detail.

Applied at the API boundary, so stored messages keep their full evidence and
an administrator reviewing them later still sees it.
"""
from __future__ import annotations

import re
from typing import Any

# "[2]", "[1, 3]", "[1,2]" — the markers the answer prompt asks for.
_CITATION = re.compile(r"[ \t]?\[\d+(?:\s*,\s*\d+)*\]")
# Grounding fields that are safe to show without the sources themselves.
_GROUNDING_KEEP = ("verdict", "doubtful", "removed", "partial")
_METADATA_DROP = ("sources", "citations", "retrieval_metadata", "context_summary",
                  "reformulated_query", "chunks_used", "evidence")


def sees_sources(user: Any) -> bool:
    is_admin = getattr(user, "is_admin", None)
    return bool(is_admin()) if callable(is_admin) else False


def strip_citations(text: str) -> str:
    """Remove [n] markers and tidy the space they leave before punctuation."""
    if not text:
        return text
    cleaned = _CITATION.sub("", text)
    return re.sub(r"[ \t]+([.,;:!?)])", r"\1", cleaned)


def _grounding(grounding: Any) -> Any:
    if not isinstance(grounding, dict):
        return grounding
    return {key: grounding[key] for key in _GROUNDING_KEEP if key in grounding}


def member_metadata(metadata: dict | None) -> dict:
    meta = {k: v for k, v in (metadata or {}).items() if k not in _METADATA_DROP}
    if "grounding" in meta:
        meta["grounding"] = _grounding(meta["grounding"])
    return meta


def member_message(message: dict) -> dict:
    """A stored message as a member sees it."""
    if message.get("role") != "assistant":
        return message
    return {
        **message,
        "content": strip_citations(message.get("content") or ""),
        "metadata": member_metadata(message.get("metadata")),
    }


def for_viewer(user: Any, message: dict) -> dict:
    return message if sees_sources(user) else member_message(message)


def member_response(result: dict) -> dict:
    """A chat answer payload as a member sees it."""
    return {
        **result,
        "answer": strip_citations(result.get("answer") or ""),
        "sources": [],
        "citations": [],
        "grounding": _grounding(result.get("grounding")),
        "metadata": member_metadata(result.get("metadata")),
    }


def member_stream_event(event: dict) -> dict:
    kind = event.get("type")
    if kind == "metadata":
        return {**event, "sources": [], "retrieval_metadata": {}}
    if kind == "content":
        return {**event, "content": strip_citations(event.get("content") or ""),
                "citations": [], "grounding": _grounding(event.get("grounding"))}
    return event


__all__ = [
    "sees_sources",
    "strip_citations",
    "member_message",
    "member_metadata",
    "member_response",
    "member_stream_event",
    "for_viewer",
]
