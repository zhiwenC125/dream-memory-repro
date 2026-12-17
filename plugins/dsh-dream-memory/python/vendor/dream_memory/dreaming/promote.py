"""D3: Promote verified notes into MEMORY.md; evict under 200-line / 25KB budget."""

from __future__ import annotations

from dataclasses import dataclass

from ..injected import InjectedStore
from ..notes import NoteStore
from ..wiki import WikiStore


@dataclass
class PromoteResult:
    verified_candidates: int
    memory_lines: int
    memory_bytes: int
    within_budget: bool


def run_promote(
    notes: NoteStore, wiki: WikiStore, injected: InjectedStore, *, goals: list[str] | None = None
) -> PromoteResult:
    committed = notes.list_committed()
    verified = [n for n in committed if n.status == "verified" and n.sources]
    index_entries = [(p.title, p.pointer()) for p in wiki.list_pages()]
    injected.rebuild_from_notes(committed, goals=goals or [], index_entries=index_entries)
    stats = injected.stats()
    return PromoteResult(
        verified_candidates=len(verified),
        memory_lines=stats["lines"],
        memory_bytes=stats["bytes"],
        within_budget=stats["within_budget"],
    )
