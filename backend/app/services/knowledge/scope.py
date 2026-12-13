"""The knowledge bases one request may draw on.

Retrieval, the answer cache, starter questions and follow-ups all take a
``KnowledgeScope`` and cannot run without one, so forgetting to scope a new
code path is an error rather than a leak. A scope names its organization and
either every base in it (people who may read the whole library, and
evaluation) or an explicit set. An empty set reaches nothing; it never means
"no filter".
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Iterable, Optional
from uuid import UUID


@dataclass(frozen=True)
class KnowledgeScope:
    organization_id: UUID
    # None: every base of the organization. Otherwise exactly these bases.
    base_ids: Optional[frozenset[UUID]]

    @classmethod
    def everything(cls, organization_id: UUID) -> "KnowledgeScope":
        """Every base of the organization: for people who manage the library, and evaluation runs."""
        return cls(organization_id=organization_id, base_ids=None)

    @classmethod
    def only(cls, organization_id: UUID, base_ids: Iterable[UUID]) -> "KnowledgeScope":
        return cls(organization_id=organization_id, base_ids=frozenset(base_ids))

    @property
    def is_everything(self) -> bool:
        return self.base_ids is None

    def allows(self, base_id: Optional[UUID]) -> bool:
        return self.base_ids is None or (base_id is not None and base_id in self.base_ids)

    def key(self) -> str:
        """A stable label for caches: the same scope always gives the same key."""
        if self.base_ids is None:
            return "all"
        raw = ",".join(sorted(str(b) for b in self.base_ids))
        return "kb:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

    def sql_filter(self, column: str, param: str = "knowledge_base_ids") -> tuple[Optional[str], dict]:
        """A WHERE clause restricting ``column`` to this scope (None when it is every base)."""
        if self.base_ids is None:
            return None, {}
        return f"{column} = ANY(:{param})", {param: sorted(self.base_ids, key=str)}


__all__ = ["KnowledgeScope"]
