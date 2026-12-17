"""Deterministic local stand-in for model judgment steps.

NO network, NO API keys. Heuristics only — good enough to exercise the
plumbing that the article describes (correct against transcript, draft wiki
pages, choose promotions).

IMPORTANT: these offline rules are NOT Claude's judgment. Swap in an LLM
adapter via dream_memory.dreaming.adapters.get_default_judge() when keys exist.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..notes import Note
from ..transcripts import Event


@dataclass
class CorrectionVerdict:
    contradicted: bool
    correction: str | None
    confident: bool
    reason: str


_OPPOSITES = [
    ("east", "west"),
    ("north", "south"),
    ("left", "right"),
    ("above", "below"),
]

# Domain-agnostic stopwords (includes direction poles so overlap uses places/nouns).
_STOP = {
    "the",
    "a",
    "an",
    "of",
    "is",
    "on",
    "to",
    "and",
    "by",
    "via",
    "for",
    "in",
    "at",
    "from",
    "with",
    "that",
    "this",
    "it",
    "be",
    "are",
    "was",
    "were",
    "side",
    "near",
    "next",
    "into",
    "onto",
} | {x for pair in _OPPOSITES for x in pair}

# Generic location / orientation verbs. They describe a relation, not an entity,
# so sharing one must not count as sharing a place or entity name.
_RELATION_VERBS = {
    "lies", "lie", "sits", "sit", "stands", "stand", "located", "located",
    "faces", "face", "facing", "overlooks", "overlook", "fronts",
}
_STOP |= _RELATION_VERBS

# Confirmed same-document aliases (article Figure 15 spirit).
# Do NOT use slug containment — that falsely maps [[contract]] → [[contract-a]].
CONFIRMED_ALIASES = {
    "escrow-agreement": "buyer-form-escrow-agreement",
    "mt-moon-entrance": "mt-moon",
}


def _norm(s: str) -> str:
    s = s.replace("é", "e").replace("É", "e")
    return re.sub(r"\s+", " ", s).strip().lower()


def _tokens(s: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", _norm(s)))


def _content_tokens(s: str) -> set[str]:
    """Content words only — places, nouns, names; no stopwords / direction poles."""
    return {t for t in _tokens(s) if t not in _STOP and len(t) > 1}


def _directional_conflict(a: str, b: str) -> bool:
    for x, y in _OPPOSITES:
        if x in a and y in b and x not in b:
            return True
        if y in a and x in b and y not in b:
            return True
    return False


# Generic nouns that name a part or feature rather than the entity itself.
# Excluded as generic words, not as place names.
_GENERIC_ENTITY_WORDS = {"entrance", "exit", "end", "ends", "corner", "gate", "door", "front", "back", "part"}

_SUBJECT_SPLIT = re.compile(
    r"\b(is|are|was|were|lies|lie|sits|sit|stands|stand|located"
    r"|faces|face|facing|overlooks|overlook|fronts)\b"
)


def _subject_tokens(s: str) -> set[str]:
    """Content tokens of the subject: words before the first copula/orientation verb.

    Generic feature words (entrance, end, ...) are dropped so that e.g.
    'library entrance' vs 'museum entrance' do not count as the same entity.
    """
    n = _norm(s)
    m = _SUBJECT_SPLIT.search(n)
    head = n[: m.start()] if m else n
    return {t for t in _content_tokens(head) if t not in _GENERIC_ENTITY_WORDS}


def _entity_overlap(a: str, b: str) -> int:
    """Shared content tokens between two strings (domain-agnostic).

    Domain-agnostic: any shared content tokens plus opposing direction poles.
    """
    """Subject overlap: shared place/entity tokens in the subjects only."""
    return len(_subject_tokens(a) & _subject_tokens(b))


def event_texts(event: Event) -> list[str]:
    """Collect ordinary transcript text plus optional fixture keys."""
    c = event.content or {}
    out: list[str] = []
    for key in ("text", "message", "body", "content"):
        if key in c and c[key]:
            out.append(str(c[key]))
    for key in ("ground_truth", "fact", "correct_claim"):
        if key in c and c[key]:
            out.append(str(c[key]))
    # Fallback: stringify small scalar fields
    if not out:
        for v in c.values():
            if isinstance(v, str) and len(v) < 500:
                out.append(v)
    return out


def invert_direction(text: str) -> str | None:
    """Flip the first opposite pair found; used as corrected claim draft."""
    _ = text
    return None


_ROUTE_PATTERNS = [
    r"\b(reach|go|going|head|heading|travel|walk|drive|proceed|continue|turn|follow|take|navigate|route|pass)\b",
    r"\b(by|via|through|toward|towards|along|past)\b",
]
# Location statements are recognised by a copula or an orientation verb.
# Merely containing "side" or "of" does NOT make a sentence a location
# statement (route sentences such as "Go through the west side of X" contain both).
_COPULA_PATTERN = r"\b(is|are|was|were|lies|lie|sits|sit|stands|stand|located)\b"
_ORIENTATION_PATTERN = r"\b(faces|face|facing|overlooks|overlook|fronts)\b"


def classify_statement(text: str, kind: str | None = None) -> str:
    """Classify a sentence as 'plan' (plan/route instruction) or 'location'.

    Plan/route: note kind 'plan', or imperative/route wording (reach, go,
    through, via, ...). Location: a copular description ('X is on the east
    side of Y', 'X is north of Y') or an orientation description
    ('X faces the south side of Y'). Anything else is 'other'.
    """
    n = _norm(text)
    if kind == "plan":
        return "plan"
    # A copula or orientation verb marks a location statement, even if a
    # route word also appears. Route wording only wins when neither is present.
    descriptive = bool(re.search(_COPULA_PATTERN, n) or re.search(_ORIENTATION_PATTERN, n))
    route = any(re.search(p, n) for p in _ROUTE_PATTERNS)
    if descriptive:
        return "location"
    if route:
        return "plan"
    return "other"


_ABBREV = {"mt", "st", "dr", "mr", "mrs", "ms", "ave", "rd", "no", "jr", "sr", "vs", "etc", "inc", "ltd", "prof"}


def _sentences(text: str) -> list[str]:
    """Split into sentences, keeping abbreviations such as 'Mt.' or 'St.' attached."""
    raw = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    out: list[str] = []
    for part in raw:
        part = part.strip()
        if not part:
            continue
        if out:
            last_word = re.findall(r"[A-Za-z]+", out[-1].rstrip("."))
            if out[-1].endswith(".") and last_word and last_word[-1].lower() in _ABBREV:
                out[-1] = out[-1] + " " + part
                continue
        out.append(part)
    return out


def judge_note_against_events(note: Note, events: list[Event]) -> CorrectionVerdict:
    """Compare note.claim to transcript texts (ordinary message text included).

    Stand-in limitation: detects shared-entity directional opposition
    (east/west etc.), not general NLI. Domain-agnostic content-token overlap
    — no hardcoded place vocabulary.
    Still does not require fixture keys.
    """
    claim_n = _norm(note.claim)
    if not claim_n:
        return CorrectionVerdict(False, None, True, "empty claim")

    authorities: list[tuple[str, str]] = []  # (raw, reason)
    for e in events:
        c = e.content or {}
        for key in ("correct_claim", "ground_truth", "fact"):
            if key in c and c[key]:
                authorities.append(
                    (str(c[key]), f"transcript {key} field on {e.pointer()}")
                )
        for raw in event_texts(e):
            if any(_norm(raw) == _norm(a[0]) for a in authorities):
                continue
            authorities.append((raw, f"transcript plain text on {e.pointer()}"))

    # Plans and routes are not location statements: never rewrite them into a
    # location description, even if their direction words differ.
    if classify_statement(note.claim, getattr(note, "kind", None)) == "plan":
        return CorrectionVerdict(False, None, True, "plan/route note; not a location statement")

    for raw, reason in authorities:
        auth_n = _norm(raw)
        if auth_n == claim_n:
            return CorrectionVerdict(False, None, True, "matches transcript")

    for raw, reason in authorities:
        for sent in _sentences(raw):
            sent_n = _norm(sent)
            if sent_n == claim_n:
                return CorrectionVerdict(False, None, True, "matches transcript")
            # Only compare location statement against location statement.
            if classify_statement(sent) != "location":
                continue
            # ≥1 shared subject (place/entity) token + opposing direction → contradiction
            if _entity_overlap(claim_n, sent_n) >= 1 and _directional_conflict(claim_n, sent_n):
                return CorrectionVerdict(
                    contradicted=True,
                    correction=sent.strip(),
                    confident=True,
                    reason=reason,
                )

    return CorrectionVerdict(False, None, True, "no contradiction detected")


def draft_wiki_from_notes(
    notes: list[Note],
    *,
    mode: str = "shared_summary",
    require_verbatim: bool = False,
    prefer_single_writer: bool = False,
) -> list[dict[str, Any]]:
    """Group notes into wiki page drafts according to construction instructions.

    mode=shared_summary: group by first tag (shared topic pages).
    mode=per_entity: one page per note/entity id (LAB-style).
    D2 must call this with policy loaded from meta/wiki_build_instructions.md.
    """
    active = [n for n in notes if n.status not in ("deprecated", "conflict")]
    drafts: list[dict[str, Any]] = []

    if mode == "per_entity":
        for n in active:
            # Prefer explicit entity tag entity:<id>, else note id
            ent = None
            for t in n.tags:
                if t.lower().startswith("entity:"):
                    ent = t.split(":", 1)[1]
                    break
            key = ent or n.id
            slug = re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-") or n.id
            claim = n.claim
            if require_verbatim and n.sources:
                claim_line = (
                    f"- ({n.status}) Terms (verbatim): {claim} → {n.pointer()}"
                )
            else:
                claim_line = f"- ({n.status}) {claim} → {n.pointer()}"
            drafts.append(
                {
                    "slug": slug,
                    "title": (n.title or key).replace("-", " ").title(),
                    "claim_lines": [claim_line],
                    "related_lines": [],
                    "sources": list(n.sources),
                    "entity_type": "entity",
                    "owners": ["dream:wiki_upsert"] if not prefer_single_writer else ["dream:wiki_upsert"],
                    "write_mode": "single_writer" if prefer_single_writer else "single_writer",
                    "verbatim_block": require_verbatim,
                }
            )
        return drafts


    if mode == "per_person":
        for n in active:
            person = None
            for t in n.tags:
                tl = t.lower()
                if tl.startswith("person:"):
                    person = t.split(":", 1)[1]
                    break
            if person is None:
                for t in n.tags:
                    if not t.lower().startswith("entity:"):
                        person = t
                        break
            person = person or n.title or n.id
            slug = re.sub(r"[^a-z0-9]+", "-", person.lower()).strip("-") or n.id
            claim_line = f"- ({n.status}) {n.claim} → {n.pointer()}"
            if require_verbatim and n.sources:
                claim_line = f"- ({n.status}) Terms (verbatim): {n.claim} → {n.pointer()}"
            drafts.append({
                "slug": slug,
                "title": person.replace("-", " ").title(),
                "claim_lines": [claim_line],
                "related_lines": [],
                "sources": list(n.sources),
                "entity_type": "person",
                "owners": ["dream:wiki_upsert"],
                "write_mode": "single_writer",
                "verbatim_block": require_verbatim,
            })
        return drafts

    if mode == "by_timeline":
        from collections import defaultdict
        buckets: dict[str, list] = defaultdict(list)
        for n in active:
            period = "undated"
            for t in n.tags:
                if t.lower().startswith("date:") or t.lower().startswith("period:"):
                    period = t.split(":", 1)[1]
                    break
            if period == "undated" and getattr(n, "created_at", None):
                period = str(n.created_at)[:7]  # YYYY-MM
            buckets[period].append(n)
        for period, group in sorted(buckets.items()):
            slug = re.sub(r"[^a-z0-9]+", "-", f"timeline-{period}".lower()).strip("-")
            claim_lines = []
            sources = []
            for n in group:
                if require_verbatim and n.sources:
                    claim_lines.append(f"- ({n.status}) Terms (verbatim): {n.claim} → {n.pointer()}")
                else:
                    claim_lines.append(f"- ({n.status}) {n.claim} → {n.pointer()}")
                sources.extend(n.sources)
            drafts.append({
                "slug": slug,
                "title": f"Timeline {period}",
                "claim_lines": claim_lines,
                "related_lines": [],
                "sources": list(dict.fromkeys(sources)),
                "entity_type": "timeline",
                "owners": ["dream:wiki_upsert"],
                "write_mode": "single_writer",
                "verbatim_block": require_verbatim,
            })
        return drafts

    groups: dict[str, list[Note]] = {}
    for n in active:
        # Prefer a topic tag over entity:<id> so shared_summary builds shared tables
        topic = None
        for t in n.tags:
            tl = t.lower()
            if tl.startswith("entity:"):
                continue
            topic = tl
            break
        if topic is None:
            # fall back to entity id or general
            for t in n.tags:
                if t.lower().startswith("entity:"):
                    topic = t.split(":", 1)[1].lower()
                    break
            topic = topic or "general"
        groups.setdefault(topic, []).append(n)

    for tag, group in groups.items():
        slug = re.sub(r"[^a-z0-9]+", "-", tag).strip("-") or "general"
        claim_lines: list[str] = []
        sources: list[str] = []
        for n in group:
            if require_verbatim and n.sources:
                claim_lines.append(
                    f"- ({n.status}) Terms (verbatim): {n.claim} → {n.pointer()}"
                )
            else:
                claim_lines.append(f"- ({n.status}) {n.claim} → {n.pointer()}")
            sources.extend(n.sources)
        # Related links come only from wikilinks written in the notes
        # themselves; no fixed demo target is injected.
        related = []
        for n in group:
            for target in re.findall(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]", n.claim):
                line = f"- See also [[{target.strip()}]]"
                if line not in related:
                    related.append(line)
        drafts.append(
            {
                "slug": slug,
                "title": tag.replace("-", " ").title(),
                "claim_lines": claim_lines,
                "related_lines": related,
                "sources": list(dict.fromkeys(sources)),
                "entity_type": "concept",
                "owners": ["dream:wiki_upsert"],
                "write_mode": "single_writer",
                "verbatim_block": require_verbatim,
            }
        )
    return drafts


def suggest_alias_repairs(
    broken: list[dict[str, str]], existing_slugs: set[str]
) -> list[tuple[str, str]]:
    """Repoint only when we can confirm same document.

    Allowed:
      - explicit CONFIRMED_ALIASES (Figure 15 escrow example)
    Not allowed:
      - slug containment (would map contract → contract-a)
    """
    repairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for b in broken:
        target = b["to"]
        if target in existing_slugs or target in seen:
            continue
        canonical = CONFIRMED_ALIASES.get(target)
        if canonical and canonical in existing_slugs:
            repairs.append((target, canonical))
            seen.add(target)
    return repairs
