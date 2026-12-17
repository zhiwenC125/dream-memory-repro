"""memory-root directory layout (architecture repro §2.2, simplified for MVP)."""

from __future__ import annotations

import json
from pathlib import Path


class MemoryRoot:
    def __init__(self, root: Path | str):
        self.root = Path(root)

    @property
    def memory_md(self) -> Path:
        return self.root / "MEMORY.md"

    @property
    def meta(self) -> Path:
        return self.root / "meta"

    @property
    def budgets_json(self) -> Path:
        return self.meta / "budgets.json"

    @property
    def access_stats(self) -> Path:
        return self.meta / "access-stats.jsonl"

    @property
    def transcripts(self) -> Path:
        return self.root / "transcripts" / "sessions"

    @property
    def transcript_index(self) -> Path:
        return self.root / "transcripts" / "index" / "sessions.sqlite"

    @property
    def notes(self) -> Path:
        return self.root / "notes"

    @property
    def notes_staging(self) -> Path:
        return self.notes / "_staging"

    @property
    def notes_by_date(self) -> Path:
        return self.notes / "by-date"

    @property
    def wiki(self) -> Path:
        return self.root / "wiki"

    @property
    def wiki_pages(self) -> Path:
        return self.wiki / "pages"

    @property
    def wiki_index(self) -> Path:
        return self.wiki / "index.md"

    @property
    def wiki_graph(self) -> Path:
        return self.wiki / "_graph"

    @property
    def wiki_links(self) -> Path:
        return self.wiki_graph / "links.json"

    @property
    def wiki_broken(self) -> Path:
        return self.wiki_graph / "broken-links.json"

    @property
    def dreaming(self) -> Path:
        return self.root / "dreaming"

    @property
    def dream_queue(self) -> Path:
        return self.dreaming / "queue"

    @property
    def dream_audits(self) -> Path:
        return self.dreaming / "audits"

    @property
    def dream_snapshots(self) -> Path:
        return self.dreaming / "snapshots"

    @property
    def dream_locks(self) -> Path:
        return self.dreaming / "locks"

    @property
    def wiki_archive(self) -> Path:
        return self.wiki / "_archive"

    @property
    def entity_ownership(self) -> Path:
        return self.meta / "entity-ownership.json"

    def ensure_layout(self) -> None:
        for p in (
            self.meta,
            self.transcripts,
            self.transcript_index.parent,
            self.notes_staging,
            self.notes_by_date,
            self.wiki_pages,
            self.wiki_graph,
            self.wiki_archive,
            self.dream_queue / "pending",
            self.dream_queue / "running",
            self.dream_queue / "done",
            self.dream_queue / "failed",
            self.dream_queue / "proposals",
            self.dream_audits,
            self.dream_snapshots,
            self.dream_locks,
        ):
            p.mkdir(parents=True, exist_ok=True)

        if not self.budgets_json.exists():
            budgets = {
                "injected": {
                    "max_lines": 200,
                    "max_bytes": 25600,
                    "policy": "fail_closed_on_overflow",
                    "overflow_action": "demote_body_keep_pointer",
                },
                "notes": {"max_note_bytes": 16384},
                "wiki": {"max_wiki_to_corpus_ratio": 1.0},
            }
            self.budgets_json.write_text(
                json.dumps(budgets, indent=2) + "\n", encoding="utf-8"
            )

        if not self.memory_md.exists():
            self.memory_md.write_text(
                "---\n"
                "layer: injected\n"
                "budget_lines: 200\n"
                "budget_bytes: 25600\n"
                "---\n\n"
                "# Active Goals\n\n"
                "# Standing Rules (verified only)\n\n"
                "# Memory Index\n\n",
                encoding="utf-8",
            )

        if not self.wiki_index.exists():
            self.wiki_index.write_text(
                "---\nslug: index\ntitle: Wiki Index\n---\n\n# Wiki Index\n\n",
                encoding="utf-8",
            )

        if not self.wiki_links.exists():
            self.wiki_links.write_text("[]\n", encoding="utf-8")

        if not self.wiki_broken.exists():
            self.wiki_broken.write_text("[]\n", encoding="utf-8")

        if not self.entity_ownership.exists():
            self.entity_ownership.write_text("{}\n", encoding="utf-8")
