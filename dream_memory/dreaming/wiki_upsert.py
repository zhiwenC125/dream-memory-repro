"""D2: Incremental wiki build/update from notes.

Article: dreaming adds/edits/prunes and merges duplicates; checks claims
against sources. This module must NOT wholesale overwrite manual edits.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..notes import NoteStore
from ..transcripts import TranscriptStore
from ..wiki import WikiPage, WikiStore
from .standin import (
    CONFIRMED_ALIASES,
    draft_wiki_from_notes,
    event_texts,
    judge_note_against_events,
)

CLAIMS_START = "<!-- dream:claims -->"
CLAIMS_END = "<!-- /dream:claims -->"


@dataclass
class WikiUpsertResult:
    pages_written: int = 0
    slugs: list[str] = field(default_factory=list)
    merged_duplicates: list[tuple[str, str]] = field(default_factory=list)
    claims_checked: int = 0
    claims_flagged: int = 0
    preserved_manual: int = 0


def _ensure_claims_region(body: str, claim_lines: list[str], related_lines: list[str]) -> str:
    """Insert or replace only the managed claims region; keep the rest."""
    block_lines = ["## Claims", CLAIMS_START, *claim_lines, CLAIMS_END]
    if related_lines:
        block_lines += ["", "## Related", *related_lines]
    block = "\n".join(block_lines) + "\n"

    if CLAIMS_START in body and CLAIMS_END in body:
        pattern = re.compile(
            re.escape(CLAIMS_START) + r".*?" + re.escape(CLAIMS_END),
            re.DOTALL,
        )
        inner = "\n".join([CLAIMS_START, *claim_lines, CLAIMS_END])
        new_body, n = pattern.subn(inner, body, count=1)
        if n:
            # Refresh Related section lines that we own only if marked similarly —
            # keep simple: leave Related outside markers alone if already present.
            return new_body

    # Try replace an existing ## Claims section through next ## or EOF
    claims_sec = re.compile(r"(^##\s+Claims\s*\n)(.*?)(?=^##\s+|\Z)", re.M | re.S)
    if claims_sec.search(body):
        replacement = "## Claims\n" + CLAIMS_START + "\n" + "\n".join(claim_lines) + "\n" + CLAIMS_END + "\n"
        return claims_sec.sub(replacement, body, count=1)

    # No claims section: append without deleting existing content.
    if body and not body.endswith("\n"):
        body += "\n"
    return body + "\n" + block


def _merge_claim_lines(existing_body: str, new_lines: list[str]) -> list[str]:
    """Union claim lines by note pointer or exact text; keep prior extras."""
    existing: list[str] = []
    if CLAIMS_START in existing_body and CLAIMS_END in existing_body:
        inner = existing_body.split(CLAIMS_START, 1)[1].split(CLAIMS_END, 1)[0]
        existing = [ln.strip() for ln in inner.splitlines() if ln.strip()]
    else:
        m = re.search(r"^##\s+Claims\s*\n(.*?)(?=^##\s+|\Z)", existing_body, re.M | re.S)
        if m:
            existing = [ln.strip() for ln in m.group(1).splitlines() if ln.strip().startswith("-")]

    by_key: dict[str, str] = {}

    def key(line: str) -> str:
        m = re.search(r"notes:[\w]+", line)
        return m.group(0) if m else line

    for ln in existing:
        by_key[key(ln)] = ln
    for ln in new_lines:
        by_key[key(ln)] = ln  # newer note status/claim wins for same pointer
    # Preserve order: old keys first, then new
    ordered: list[str] = []
    seen: set[str] = set()
    for ln in existing + new_lines:
        k = key(ln)
        if k in seen:
            continue
        seen.add(k)
        ordered.append(by_key[k])
    return ordered


def _new_page_body(title: str, claim_lines: list[str], related_lines: list[str]) -> str:
    parts = [
        f"# {title}",
        "",
        "## Summary",
        f"Maintained incrementally by Dreaming from memory notes.",
        "",
        "## Claims",
        CLAIMS_START,
        *claim_lines,
        CLAIMS_END,
    ]
    if related_lines:
        parts += ["", "## Related", *related_lines]
    return "\n".join(parts) + "\n"



def _outside_claims_lines(body: str) -> list[str]:
    """Return non-empty body lines that are outside the claims region."""
    text = body
    if CLAIMS_START in text and CLAIMS_END in text:
        pattern = re.compile(
            r"(?:^##\s+Claims\s*\n)?"
            + re.escape(CLAIMS_START)
            + r".*?"
            + re.escape(CLAIMS_END)
            + r"\n?",
            re.DOTALL | re.MULTILINE,
        )
        text = pattern.sub("", text, count=1)
    else:
        text = re.sub(
            r"^##\s+Claims\s*\n.*?(?=^##\s+|\Z)",
            "",
            text,
            count=1,
            flags=re.MULTILINE | re.DOTALL,
        )
    return [ln.rstrip() for ln in text.splitlines() if ln.strip()]


def _append_outside_claims(dst_body: str, src_body: str, alias: str) -> str:
    """Append alias lines outside claims that are not already on the canonical page."""
    present = {ln.strip() for ln in dst_body.splitlines() if ln.strip()}
    missing: list[str] = []
    for ln in _outside_claims_lines(src_body):
        stripped = ln.strip()
        if stripped in present or stripped in dst_body:
            continue
        missing.append(ln)
        present.add(stripped)
    if not missing:
        return dst_body
    if dst_body and not dst_body.endswith("\n"):
        dst_body += "\n"
    return dst_body + "\n## Merged from " + alias + "\n" + "\n".join(missing) + "\n"


def _merge_duplicates(wiki: WikiStore, result: WikiUpsertResult) -> None:
    """Merge pages that share a confirmed alias relationship."""
    pages = {p.slug: p for p in wiki.list_pages()}
    for alias, canonical in CONFIRMED_ALIASES.items():
        if alias in pages and canonical in pages:
            src = pages[alias]
            dst = pages[canonical]
            # Move unique claim lines into canonical, then redirect + remove alias page.
            merged_claims = _merge_claim_lines(dst.body, _merge_claim_lines(src.body, []))
            # Keep alias body text that sits outside the claims region,
            # whether or not it contains any particular marker word.
            dst.body = _ensure_claims_region(dst.body, merged_claims, [])
            dst.body = _append_outside_claims(dst.body, src.body, alias)
            dst.sources = list(dict.fromkeys(dst.sources + src.sources))
            wiki.upsert(dst)
            wiki.rewrite_links(alias, canonical)
            # Remove duplicate page file
            path = wiki.page_path(alias)
            if path.exists():
                path.unlink()
            result.merged_duplicates.append((alias, canonical))
            wiki._refresh_graph()


def _check_claims_against_sources(
    wiki: WikiStore,
    notes: NoteStore,
    transcripts: TranscriptStore | None,
    result: WikiUpsertResult,
) -> None:
    if transcripts is None:
        return
    for page in wiki.list_pages():
        for m in re.finditer(r"\(.*?\)\s+(.*?)\s+→\s+(notes:[\w]+)", page.body):
            claim, pointer = m.group(1).strip(), m.group(2)
            note_id = pointer.split(":", 1)[1]
            note = notes.get(note_id)
            result.claims_checked += 1
            if not note:
                continue
            events = []
            for src in note.sources:
                if src.startswith("transcript:"):
                    ev = transcripts.resolve_pointer(src)
                    if ev:
                        events.append(ev)
            if not events:
                continue
            # Use note.claim (canonical) vs events
            verdict = judge_note_against_events(note, events)
            if verdict.contradicted:
                result.claims_flagged += 1
                flag = f"<!-- dream:source-check fail: {verdict.reason} -->"
                if flag not in page.body:
                    page.body += f"\n{flag}\n"
                    wiki.upsert(page)


def run_wiki_upsert(
    notes: NoteStore,
    wiki: WikiStore,
    transcripts: TranscriptStore | None = None,
) -> WikiUpsertResult:
    result = WikiUpsertResult()
    committed = notes.list_committed()
    drafts = draft_wiki_from_notes(committed)

    for d in drafts:
        existing = wiki.get(d["slug"])
        claim_lines = list(d["claim_lines"])
        related_lines = list(d.get("related_lines") or [])
        sources = list(d["sources"])

        if existing:
            if "MANUAL" in existing.body or "MANUAL EDIT" in existing.body:
                result.preserved_manual += 1
            claim_lines = _merge_claim_lines(existing.body, claim_lines)
            new_body = _ensure_claims_region(existing.body, claim_lines, related_lines)
            # If related lines not present and we have some, append once
            for rel in related_lines:
                if rel not in new_body:
                    if "## Related" not in new_body:
                        new_body += "\n## Related\n"
                    new_body += rel + "\n"
            sources = list(dict.fromkeys(sources + existing.sources))
            page = WikiPage(
                slug=d["slug"],
                title=existing.title or d["title"],
                body=new_body,
                sources=sources,
                entity_type=existing.entity_type or d.get("entity_type", "concept"),
                owners=existing.owners or ["dream:wiki_upsert"],
                write_mode=existing.write_mode or "single_writer",
                id=existing.id,
            )
        else:
            page = WikiPage(
                slug=d["slug"],
                title=d["title"],
                body=_new_page_body(d["title"], claim_lines, related_lines),
                sources=sources,
                entity_type=d.get("entity_type", "concept"),
                owners=["dream:wiki_upsert"],
                write_mode="single_writer",
            )

        wiki.upsert(page)
        result.pages_written += 1
        result.slugs.append(page.slug)

    _merge_duplicates(wiki, result)
    _check_claims_against_sources(wiki, notes, transcripts, result)
    return result
