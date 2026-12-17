"""Online session harness surface: inject → (optional search/read) → note draft/commit.

Keeps salience decisions out of the critical path quality-wise: the demo uses
an explicit/heuristic writer. Article tension: writing memory mid-task distracts;
we stage notes asynchronously (here: staging dir) then commit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .injected import InjectedLoad, InjectedStore
from .notes import Note, NoteStore
from .paths import MemoryRoot
from .transcripts import Event, TranscriptStore
from .wiki import WikiStore


@dataclass
class Session:
    session_id: str
    root: MemoryRoot
    transcripts: TranscriptStore
    notes: NoteStore
    wiki: WikiStore
    injected: InjectedStore
    injected_load: InjectedLoad | None = None
    events: list[Event] = field(default_factory=list)

    @classmethod
    def start(cls, root: MemoryRoot | str, session_id: str) -> "Session":
        mr = root if isinstance(root, MemoryRoot) else MemoryRoot(root)
        mr.ensure_layout()
        transcripts = TranscriptStore(mr)
        notes = NoteStore(mr)
        wiki = WikiStore(mr)
        injected = InjectedStore(mr)
        load = injected.load_for_session()
        sess = cls(
            session_id=session_id,
            root=mr,
            transcripts=transcripts,
            notes=notes,
            wiki=wiki,
            injected=injected,
            injected_load=load,
        )
        # Record that injection happened (auditable).
        sess.log(
            actor="system",
            type="state_obs",
            content={
                "event": "session_start",
                "injected_lines": load.lines,
                "injected_bytes": load.bytes,
                "injected_truncated": load.truncated,
            },
        )
        return sess

    def log(self, *, actor: str, type: str, content: dict[str, Any], **kw: Any) -> Event:
        evt = self.transcripts.append(
            self.session_id, actor=actor, type=type, content=content, **kw
        )
        self.events.append(evt)
        return evt

    def note_draft(
        self,
        *,
        title: str,
        claim: str,
        kind: str = "fact",
        status: str = "hypothesis",
        sources: list[str] | None = None,
        evidence: str = "",
        rule: str = "",
        tags: list[str] | None = None,
        scope: str = "task",
    ) -> Note:
        # Default source: most recent event if sources is None.
        # Explicit empty list [] means "no sources" (gates verified commits).
        if sources is None:
            src = [self.events[-1].pointer()] if self.events else []
        else:
            src = list(sources)
        note = self.notes.draft(
            title=title,
            claim=claim,
            sources=src,
            kind=kind,
            status=status,
            created_by=f"session:{self.session_id}",
            evidence=evidence,
            rule=rule,
            tags=tags,
            scope=scope,
        )
        self.log(
            actor="agent",
            type="memory_write",
            content={
                "op": "note_draft",
                "note_id": note.id,
                "title": title,
                "status": status,
                "pointer": note.pointer(),
            },
        )
        return note

    def note_commit(self, note_id: str) -> Note:
        note = self.notes.commit(note_id)
        self.log(
            actor="agent",
            type="memory_write",
            content={"op": "note_commit", "note_id": note.id, "status": note.status},
        )
        return note

    def search(self, query: str, layers: list[str] | None = None, k: int = 8) -> dict[str, list]:
        layers = layers or ["transcripts", "notes", "wiki"]
        out: dict[str, list] = {}
        if "transcripts" in layers:
            out["transcripts"] = self.transcripts.search(query, k=k)
        if "notes" in layers:
            out["notes"] = self.notes.search(query, k=k)
        if "wiki" in layers:
            out["wiki"] = self.wiki.search(query, k=k)
        return out

    def close(self) -> Event:
        return self.log(
            actor="system",
            type="state_obs",
            content={"event": "session_closed", "n_events": len(self.events)},
        )
