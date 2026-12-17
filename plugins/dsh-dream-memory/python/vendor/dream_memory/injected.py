"""L3: Injected context (MEMORY.md) with hard budget enforcement.

Claude Code reference (article): load first 200 lines OR 25 KB.
On overflow: demote rule bodies to short index pointers; never let a bloated
index wipe Standing Rules via a final prefix trim.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from .budget import BudgetLimits, assert_within_budget, measure, trim_to_budget, within_budget
from .notes import Note
from .paths import MemoryRoot


@dataclass
class InjectedLoad:
    text: str
    lines: int
    bytes: int
    truncated: bool
    hit_limit: str | None


class InjectedStore:
    def __init__(self, root: MemoryRoot, limits: BudgetLimits | None = None):
        self.root = root
        self.root.ensure_layout()
        self.limits = limits or BudgetLimits.from_root(root)

    def load_for_session(self) -> InjectedLoad:
        """Harness entrypoint: return budget-trimmed MEMORY.md for a new session."""
        raw = self.root.memory_md.read_text(encoding="utf-8")
        trimmed = trim_to_budget(raw, self.limits)
        return InjectedLoad(
            text=trimmed.text,
            lines=trimmed.lines_kept,
            bytes=trimmed.bytes_kept,
            truncated=trimmed.truncated,
            hit_limit=trimmed.hit_limit,
        )

    def raw_text(self) -> str:
        return self.root.memory_md.read_text(encoding="utf-8")

    def write(self, text: str, *, enforce: bool = True) -> None:
        if enforce:
            assert_within_budget(text, self.limits)
        self.root.memory_md.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")

    def _header(self) -> str:
        return (
            "---\n"
            "layer: injected\n"
            f"budget_lines: {self.limits.max_lines}\n"
            f"budget_bytes: {self.limits.max_bytes}\n"
            f"updated_at: {time.strftime('%Y-%m-%dT%H:%M:%S%z')}\n"
            "updated_by: dream:promote\n"
            "---\n\n"
        )

    def _goals_block(self, goals: list[str]) -> str:
        block = "# Active Goals\n"
        for g in goals:
            block += f"- {g}\n"
        return block + "\n"

    def _rule_line(self, note: Note) -> str:
        # Keep short so many notes still leave room for an index.
        claim = note.claim.strip().replace("\n", " ")
        if len(claim) > 80:
            claim = claim[:77] + "..."
        return f"- [{note.kind}] {claim} → {note.pointer()}\n"

    def _index_line_wiki(self, label: str, pointer: str) -> str:
        return f"- {label} → {pointer}\n"

    def _index_line_note(self, note: Note) -> str:
        return f"- (demoted) {note.title or note.id} → {note.pointer()}\n"

    def rebuild_from_notes(
        self,
        notes: list[Note],
        *,
        goals: list[str] | None = None,
        index_entries: list[tuple[str, str]] | None = None,
    ) -> str:
        """Build MEMORY.md under budget without a destructive final trim.

        Strategy:
          1. Fixed header + goals
          2. Fit as many standing-rule lines as budget allows (short form)
          3. Fill remaining budget with wiki index + demoted note pointers
          4. If pointers still do not fit, keep a compact overflow summary so
             the index stays usable (search notes/wiki layers)
        """
        goals = goals or []
        index_entries = list(index_entries or [])

        verified = [
            n
            for n in notes
            if n.status == "verified" and n.sources and n.status not in ("conflict", "deprecated")
        ]
        verified.sort(key=lambda n: (n.promote_score, n.access_count, n.updated_at), reverse=True)

        header = self._header()
        goals_block = self._goals_block(goals)
        rules_header = "# Standing Rules (verified only)\n"
        index_header = "# Memory Index\n"

        # --- Phase A: fit standing rules (guarantee progress without full index) ---
        rules_kept: list[str] = []
        demoted: list[Note] = []
        for note in verified:
            line = self._rule_line(note)
            candidate = header + goals_block + rules_header + "".join(rules_kept) + line + "\n" + index_header
            # Reserve at least a few lines for index usability.
            if within_budget(candidate, self.limits) and self._remaining_lines(candidate) >= 3:
                rules_kept.append(line)
            else:
                demoted.append(note)

        # If even one short rule cannot fit with reserve, still try without reserve.
        if not rules_kept and verified:
            line = self._rule_line(verified[0])
            candidate = header + goals_block + rules_header + line + "\n" + index_header
            if within_budget(candidate, self.limits):
                rules_kept = [line]
                demoted = verified[1:]

        base = header + goals_block + rules_header + "".join(rules_kept) + "\n" + index_header

        # --- Phase B: fill index with wiki pointers then demoted notes ---
        index_lines: list[str] = []
        omitted_notes = 0
        omitted_wiki = 0

        def try_add(line: str) -> bool:
            candidate = base + "".join(index_lines) + line
            # Leave room for a possible overflow summary line.
            summary_room = (
                "- (more) 9999 demoted notes → search notes layer; wiki → wiki:pages/\n"
            )
            if within_budget(candidate + summary_room, self.limits) or within_budget(candidate, self.limits):
                # Prefer fitting with room; if only candidate fits, still accept when near end.
                if within_budget(candidate + summary_room, self.limits):
                    index_lines.append(line)
                    return True
                # Near budget: accept if candidate alone fits and we will stop after.
                if within_budget(candidate, self.limits):
                    index_lines.append(line)
                    return True
            return False

        for label, pointer in index_entries:
            if not try_add(self._index_line_wiki(label, pointer)):
                omitted_wiki += 1

        for note in demoted:
            if not try_add(self._index_line_note(note)):
                omitted_notes += 1

        overflow_bits = []
        if omitted_notes:
            overflow_bits.append(f"{omitted_notes} demoted notes → search notes layer")
        if omitted_wiki:
            overflow_bits.append(f"{omitted_wiki} wiki entries → wiki:pages/")
        if overflow_bits:
            summary = "- (more) " + "; ".join(overflow_bits) + "\n"
            candidate = base + "".join(index_lines) + summary
            if within_budget(candidate, self.limits):
                index_lines.append(summary)
            else:
                # Drop last index lines until summary fits, keeping rules intact.
                while index_lines:
                    index_lines.pop()
                    candidate = base + "".join(index_lines) + summary
                    if within_budget(candidate, self.limits):
                        index_lines.append(summary)
                        break

        final = base + "".join(index_lines)
        if not final.endswith("\n"):
            final += "\n"

        # Fail closed without prefix-trimming away Standing Rules.
        if not within_budget(final, self.limits):
            # Emergency: keep header+goals+rules only.
            final = header + goals_block + rules_header + "".join(rules_kept) + "\n" + index_header
            final += f"- (more) {len(demoted)} demoted notes → search notes layer\n"
            if not within_budget(final, self.limits):
                # Last resort: trim rules from the end until under budget.
                while rules_kept and not within_budget(final, self.limits):
                    rules_kept.pop()
                    final = (
                        header
                        + goals_block
                        + rules_header
                        + "".join(rules_kept)
                        + "\n"
                        + index_header
                        + f"- (more) {len(verified)} notes → search notes layer\n"
                    )

        assert_within_budget(final, self.limits)
        self.write(final, enforce=True)
        return final

    def _remaining_lines(self, text: str) -> int:
        n_lines, _ = measure(text)
        return max(0, self.limits.max_lines - n_lines)

    def stats(self) -> dict:
        text = self.raw_text()
        n_lines, n_bytes = measure(text)
        return {
            "lines": n_lines,
            "bytes": n_bytes,
            "max_lines": self.limits.max_lines,
            "max_bytes": self.limits.max_bytes,
            "within_budget": within_budget(text, self.limits),
        }
