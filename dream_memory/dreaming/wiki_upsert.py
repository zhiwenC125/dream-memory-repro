"""D2: Incremental wiki build/update from notes.

Article: dreaming adds/edits/prunes and merges duplicates; checks claims
against sources. This module must NOT wholesale overwrite manual edits.
Duplicate merge keeps body text outside the claims region without requiring
the word MANUAL.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..notes import NoteStore
from ..transcripts import TranscriptStore
from ..wiki import WikiPage, WikiStore
from .instructions import load_policy
from .standin import (
    CONFIRMED_ALIASES,
    draft_wiki_from_notes,
    judge_note_against_events,
)

CLAIMS_START = "<!-- dream:claims -->"
CLAIMS_END = "<!-- /dream:claims -->"

_STOP = {
    "the", "a", "an", "of", "is", "on", "to", "and", "by", "via", "for", "in",
    "at", "from", "with", "page", "wiki", "summary", "claims", "related",
    "maintained", "incrementally", "dreaming", "memory", "notes", "see", "also",
}


@dataclass
class WikiUpsertResult:
    pages_written: int = 0
    slugs: list[str] = field(default_factory=list)
    merged_duplicates: list[tuple[str, str]] = field(default_factory=list)
    claims_checked: int = 0
    claims_flagged: int = 0
    preserved_manual: int = 0
    instruction_mode: str = "shared_summary"
    instruction_notes: list[str] = field(default_factory=list)
    merge_reasons: list[dict] = field(default_factory=list)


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
            return new_body

    claims_sec = re.compile(r"(^##\s+Claims\s*\n)(.*?)(?=^##\s+|\Z)", re.M | re.S)
    if claims_sec.search(body):
        replacement = (
            "## Claims\n"
            + CLAIMS_START
            + "\n"
            + "\n".join(claim_lines)
            + "\n"
            + CLAIMS_END
            + "\n"
        )
        return claims_sec.sub(replacement, body, count=1)

    if body and not body.endswith("\n"):
        body += "\n"
    return body + "\n" + block


def _merge_claim_lines(
    existing_body: str, new_lines: list[str], *, by_text: bool = False
) -> list[str]:
    """Union claim lines; keep prior extras.

    by_text=False (incremental D2 update): key by notes: pointer, so a
    corrected note replaces its earlier claim line on the same page.
    by_text=True (duplicate-page merge): key by normalized line text, so two
    different claims that cite the same note pointer are both kept, while an
    identical line is not duplicated.
    """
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
        if by_text:
            return "text:" + " ".join(line.split())
        m = re.search(r"notes:[\w]+", line)
        return m.group(0) if m else line

    for ln in existing:
        by_key[key(ln)] = ln
    for ln in new_lines:
        by_key[key(ln)] = ln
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
        "Maintained incrementally by Dreaming from memory notes.",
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
        # Skip pure heading duplicates of the alias title
        missing.append(ln)
        present.add(stripped)
    if not missing:
        return dst_body
    if dst_body and not dst_body.endswith("\n"):
        dst_body += "\n"
    return dst_body + "\n## Merged from " + alias + "\n" + "\n".join(missing) + "\n"


def _tokens(text: str) -> set[str]:
    return {
        t
        for t in re.findall(r"[a-z0-9]+", text.lower())
        if t not in _STOP and len(t) > 2
    }


def _title_norm(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", title.lower())


def discover_duplicate_pairs(wiki: WikiStore) -> list[tuple[str, str, str]]:
    """Find obvious duplicate pages beyond confirmed aliases.

    Returns (alias, canonical, reason).
    Signals: confirmed aliases, explicit alias markers, identical titles,
    high Jaccard with same title, shared non-empty source pointer sets.
    NOT slug containment alone (contract vs contract-a must not merge).
    """
    pages = {p.slug: p for p in wiki.list_pages()}
    pairs: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add(a: str, c: str, reason: str) -> None:
        if a == c or a not in pages or c not in pages:
            return
        key = (a, c)
        rev = (c, a)
        if key in seen or rev in seen:
            return
        pairs.append((a, c, reason))
        seen.add(key)

    for alias, canonical in CONFIRMED_ALIASES.items():
        add(alias, canonical, "confirmed_alias")

    for slug, page in pages.items():
        m = re.search(r"<!--\s*dream:alias-of:\s*([a-z0-9-]+)\s*-->", page.body, re.I)
        if m:
            add(slug, m.group(1), "explicit_alias_marker")
        m2 = re.search(r"^aliases:\s*\[?([a-z0-9-]+)", page.body, re.I | re.M)
        if m2:
            add(slug, m2.group(1), "explicit_aliases_field")

    by_title: dict[str, list[str]] = {}
    for slug, page in pages.items():
        tn = _title_norm(page.title or "")
        if not tn:
            continue
        by_title.setdefault(tn, []).append(slug)
    for tn, slugs in by_title.items():
        if len(slugs) < 2:
            continue
        canon = sorted(slugs, key=lambda s: (len(s), s))[0]
        for s in slugs:
            if s != canon:
                add(s, canon, f"identical_title:{tn}")

    by_sources: dict[tuple[str, ...], list[str]] = {}
    for slug, page in pages.items():
        srcs = tuple(sorted({s for s in (page.sources or []) if s}))
        if len(srcs) < 1:
            continue
        by_sources.setdefault(srcs, []).append(slug)
    for srcs, slugs in by_sources.items():
        if len(slugs) < 2:
            continue
        canon = sorted(slugs, key=lambda s: (len(s), s))[0]
        for s in slugs:
            if s != canon:
                add(s, canon, "same_sources")

    slugs = sorted(pages)
    for i, a in enumerate(slugs):
        pa = pages[a]
        ta = _tokens((pa.title or "") + " " + pa.body[:400])
        if len(ta) < 5:
            continue
        for b in slugs[i + 1 :]:
            if a in b or b in a:
                if _title_norm(pa.title or "") != _title_norm(pages[b].title or ""):
                    continue
            pb = pages[b]
            tb = _tokens((pb.title or "") + " " + pb.body[:400])
            if len(tb) < 5:
                continue
            inter = len(ta & tb)
            union = len(ta | tb) or 1
            jacc = inter / union
            if jacc >= 0.85 and inter >= 5:
                if _title_norm(pa.title or "") == _title_norm(pb.title or ""):
                    if len(a) <= len(b):
                        add(b, a, f"high_jaccard_same_title:{jacc:.2f}")
                    else:
                        add(a, b, f"high_jaccard_same_title:{jacc:.2f}")
    return pairs

def _merge_one(wiki: WikiStore, alias: str, canonical: str, result: WikiUpsertResult) -> None:
    pages = {p.slug: p for p in wiki.list_pages()}
    if alias not in pages or canonical not in pages:
        return
    src = pages[alias]
    dst = pages[canonical]
    merged_claims = _merge_claim_lines(
        dst.body, _merge_claim_lines(src.body, [], by_text=True), by_text=True
    )
    dst.body = _ensure_claims_region(dst.body, merged_claims, [])
    dst.body = _append_outside_claims(dst.body, src.body, alias)
    dst.sources = list(dict.fromkeys(dst.sources + src.sources))
    wiki.upsert(dst, writer='dream:wiki_upsert')
    wiki.rewrite_links(alias, canonical)
    path = wiki.page_path(alias)
    if path.exists():
        path.unlink()
    result.merged_duplicates.append((alias, canonical))
    wiki._refresh_graph()


def _merge_duplicates(wiki: WikiStore, result: WikiUpsertResult) -> None:
    """Merge confirmed aliases and other obvious duplicate pages."""
    for item in discover_duplicate_pairs(wiki):
        alias, canonical, reason = item[0], item[1], item[2] if len(item) > 2 else "unknown"
        before = len(result.merged_duplicates)
        _merge_one(wiki, alias, canonical, result)
        if len(result.merged_duplicates) > before:
            result.merge_reasons.append({"alias": alias, "canonical": canonical, "reason": reason})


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
            _ = claim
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
            verdict = judge_note_against_events(note, events)
            if verdict.contradicted:
                result.claims_flagged += 1
                flag = f"<!-- dream:source-check fail: {verdict.reason} -->"
                if flag not in page.body:
                    page.body += f"\n{flag}\n"
                    wiki.upsert(page, writer='dream:wiki_upsert')


def run_wiki_upsert(
    notes: NoteStore,
    wiki: WikiStore,
    transcripts: TranscriptStore | None = None,
) -> WikiUpsertResult:
    result = WikiUpsertResult()
    committed = notes.list_committed()
    policy = load_policy(wiki.root)
    result.instruction_mode = policy.mode
    result.instruction_notes = list(policy.notes)
    drafts = draft_wiki_from_notes(
        committed,
        mode=policy.mode,
        require_verbatim=policy.require_verbatim,
        prefer_single_writer=policy.prefer_single_writer,
    )

    for d in drafts:
        existing = wiki.get(d["slug"])
        claim_lines = list(d["claim_lines"])
        related_lines = list(d.get("related_lines") or [])
        sources = list(d["sources"])

        if existing:
            # Count preservation whenever prior body had non-claims content
            if _outside_claims_lines(existing.body):
                result.preserved_manual += 1
            claim_lines = _merge_claim_lines(existing.body, claim_lines)
            new_body = _ensure_claims_region(existing.body, claim_lines, related_lines)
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
            body = _new_page_body(d["title"], claim_lines, related_lines)
            if d.get("verbatim_block"):
                body = body.replace(
                    "## Summary\n",
                    "## Summary\n\n## Terms (verbatim)\n\n",
                    1,
                )
            page = WikiPage(
                slug=d["slug"],
                title=d["title"],
                body=body,
                sources=sources,
                entity_type=d.get("entity_type", "concept"),
                owners=list(d.get("owners") or ["dream:wiki_upsert"]),
                write_mode=str(d.get("write_mode") or "single_writer"),
            )

        wiki.upsert(page, writer='dream:wiki_upsert')
        result.pages_written += 1
        result.slugs.append(page.slug)

    _merge_duplicates(wiki, result)
    _check_claims_against_sources(wiki, notes, transcripts, result)
    return result
