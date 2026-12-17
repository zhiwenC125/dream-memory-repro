"""L1: Memory notes with status state machine.

States (architecture repro): hypothesis → tested → verified;
conflict / deprecated never inject. Only verified (or explicit task-scope
tested) may promote to L3.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import frontmatter
from .paths import MemoryRoot

ALLOWED_STATUS = {
    "hypothesis",
    "tested",
    "verified",
    "deprecated",
    "conflict",
}
ALLOWED_KIND = {"fact", "rule", "plan", "warning", "preference"}
ALLOWED_SCOPE = {"task", "user", "global"}


@dataclass
class Note:
    id: str
    title: str
    status: str = "hypothesis"
    confidence: float = 0.0
    created_at: str = ""
    updated_at: str = ""
    created_by: str = ""
    sources: list[str] = field(default_factory=list)
    scope: str = "task"
    kind: str = "fact"
    tags: list[str] = field(default_factory=list)
    promote_score: float = 0.0
    access_count: int = 0
    claim: str = ""
    evidence: str = ""
    rule: str = ""
    body_extra: str = ""
    path: Path | None = None

    def pointer(self) -> str:
        return f"notes:{self.id}"

    def to_markdown(self) -> str:
        meta = {
            "id": self.id,
            "title": self.title,
            "layer": "notes",
            "status": self.status,
            "confidence": self.confidence,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "created_by": self.created_by,
            "sources": list(self.sources),
            "scope": self.scope,
            "kind": self.kind,
            "tags": list(self.tags),
            "promote_score": self.promote_score,
            "access_count": self.access_count,
        }
        parts = [f"## Claim\n{self.claim.strip()}\n"]
        if self.evidence.strip():
            parts.append(f"## Evidence\n{self.evidence.strip()}\n")
        if self.rule.strip():
            parts.append(f"## Rule / Plan\n{self.rule.strip()}\n")
        if self.body_extra.strip():
            parts.append(self.body_extra.strip() + "\n")
        return frontmatter.dump(meta, "\n".join(parts))

    @classmethod
    def from_markdown(cls, text: str, path: Path | None = None) -> "Note":
        meta, body = frontmatter.parse(text)
        claim = _section(body, "Claim")
        evidence = _section(body, "Evidence")
        rule = _section(body, "Rule / Plan")
        return cls(
            id=str(meta.get("id") or ""),
            title=str(meta.get("title") or ""),
            status=str(meta.get("status") or "hypothesis"),
            confidence=float(meta.get("confidence") or 0.0),
            created_at=str(meta.get("created_at") or ""),
            updated_at=str(meta.get("updated_at") or ""),
            created_by=str(meta.get("created_by") or ""),
            sources=list(meta.get("sources") or []),
            scope=str(meta.get("scope") or "task"),
            kind=str(meta.get("kind") or "fact"),
            tags=list(meta.get("tags") or []),
            promote_score=float(meta.get("promote_score") or 0.0),
            access_count=int(meta.get("access_count") or 0),
            claim=claim,
            evidence=evidence,
            rule=rule,
            path=path,
        )


def _section(body: str, name: str) -> str:
    import re

    pat = re.compile(
        rf"^##\s+{re.escape(name)}\s*\n(.*?)(?=^##\s+|\Z)",
        re.MULTILINE | re.DOTALL,
    )
    m = pat.search(body)
    return m.group(1).strip() if m else ""


class NoteStore:
    def __init__(self, root: MemoryRoot):
        self.root = root
        self.root.ensure_layout()

    def draft(
        self,
        *,
        title: str,
        claim: str,
        sources: list[str],
        kind: str = "fact",
        scope: str = "task",
        status: str = "hypothesis",
        created_by: str = "",
        evidence: str = "",
        rule: str = "",
        tags: list[str] | None = None,
        confidence: float = 0.0,
        note_id: str | None = None,
    ) -> Note:
        if status not in ALLOWED_STATUS:
            raise ValueError(f"bad status: {status}")
        if kind not in ALLOWED_KIND:
            raise ValueError(f"bad kind: {kind}")
        if scope not in ALLOWED_SCOPE:
            raise ValueError(f"bad scope: {scope}")
        # Verified requires at least one source pointer (architecture gate).
        if status == "verified" and not sources:
            raise ValueError("verified notes require at least one source pointer")

        now = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        note = Note(
            id=note_id or f"note_{uuid.uuid4().hex[:12]}",
            title=title,
            status=status,
            confidence=confidence,
            created_at=now,
            updated_at=now,
            created_by=created_by,
            sources=list(sources),
            scope=scope,
            kind=kind,
            tags=list(tags or []),
            claim=claim,
            evidence=evidence,
            rule=rule,
        )
        path = self.root.notes_staging / f"{note.id}.md"
        path.write_text(note.to_markdown(), encoding="utf-8")
        note.path = path
        return note

    def commit(self, note_id: str, *, require_source_for_verified: bool = True) -> Note:
        staging = self.root.notes_staging / f"{note_id}.md"
        if not staging.exists():
            # already committed?
            existing = self.get(note_id)
            if existing:
                return existing
            raise FileNotFoundError(f"staging note not found: {note_id}")
        note = Note.from_markdown(staging.read_text(encoding="utf-8"), path=staging)
        if require_source_for_verified and note.status == "verified" and not note.sources:
            raise ValueError("cannot commit verified note without sources")
        y = time.strftime("%Y")
        m = time.strftime("%m")
        dest_dir = self.root.notes_by_date / y / m
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / f"{note.id}.md"
        note.updated_at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        dest.write_text(note.to_markdown(), encoding="utf-8")
        staging.unlink()
        note.path = dest
        return note

    def save(self, note: Note) -> Note:
        """Overwrite an already-committed note (used by Dreaming corrections)."""
        if note.path is None or not note.path.exists():
            # find it
            found = self.get(note.id)
            if not found or found.path is None:
                raise FileNotFoundError(note.id)
            note.path = found.path
        if note.status == "verified" and not note.sources:
            raise ValueError("verified notes require sources")
        note.updated_at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        note.path.write_text(note.to_markdown(), encoding="utf-8")
        return note

    def get(self, note_id: str) -> Note | None:
        committed = list(self.root.notes_by_date.rglob(f"{note_id}.md"))
        if committed:
            path = committed[0]
            return Note.from_markdown(path.read_text(encoding="utf-8"), path=path)
        staging = self.root.notes_staging / f"{note_id}.md"
        if staging.exists():
            return Note.from_markdown(staging.read_text(encoding="utf-8"), path=staging)
        return None

    def list_committed(self) -> list[Note]:
        notes: list[Note] = []
        for path in sorted(self.root.notes_by_date.rglob("*.md")):
            notes.append(Note.from_markdown(path.read_text(encoding="utf-8"), path=path))
        return notes

    def list_staging(self) -> list[Note]:
        notes: list[Note] = []
        for path in sorted(self.root.notes_staging.glob("*.md")):
            notes.append(Note.from_markdown(path.read_text(encoding="utf-8"), path=path))
        return notes

    def search(self, query: str, k: int = 8) -> list[dict[str, Any]]:
        q = query.lower().strip()
        hits = []
        for note in self.list_committed() + self.list_staging():
            blob = f"{note.title}\n{note.claim}\n{note.evidence}\n{note.rule}".lower()
            if q and q not in blob:
                continue
            hits.append(
                {
                    "pointer": note.pointer(),
                    "title": note.title,
                    "status": note.status,
                    "kind": note.kind,
                    "claim": note.claim[:200],
                    "sources": note.sources,
                    "path": str(note.path) if note.path else None,
                }
            )
            if len(hits) >= k:
                break
        return hits
