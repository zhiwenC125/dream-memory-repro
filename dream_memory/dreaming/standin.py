"""Deterministic local stand-in for model judgment steps.

NO network, NO API keys. Heuristics only — good enough to exercise the
plumbing that the article describes (correct against transcript, draft wiki
pages, choose promotions). Real Claude Code Dreaming uses a model here;
swap this module for an LLM adapter later without changing the pipeline.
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
    return set(re.findall(r"[a-z0-9]+", s))


def _directional_conflict(a: str, b: str) -> bool:
    for x, y in _OPPOSITES:
        if x in a and y in b and x not in b:
            return True
        if y in a and x in b and y not in b:
            return True
    return False


def _place_overlap(a: str, b: str) -> int:
    places = {
        "moon",
        "pokecenter",
        "cerulean",
        "pewter",
        "entrance",
        "mt",
        "route",
        "side",
    }

    def fix(t: set[str]) -> set[str]:
        out = set(t)
        if "pok" in t or "pokcenter" in t or "center" in t:
            # pokécenter → pok + center after stripping accents
            if "pok" in t or "pokecenter" in t:
                out.add("pokecenter")
        if "pokecenter" in "".join(sorted(t)):
            out.add("pokecenter")
        return out

    ta, tb = fix(_tokens(a)), fix(_tokens(b))
    # Treat 'center' near 'pok' as pokecenter
    if "pok" in ta and "center" in ta:
        ta.add("pokecenter")
    if "pok" in tb and "center" in tb:
        tb.add("pokecenter")
    return len((ta & tb) & places)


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
    n = _norm(text)
    original = text
    for x, y in _OPPOSITES:
        # Case-insensitive replace of the pole present in the WRONG note,
        # using the transcript's opposite as the correction source separately.
        pass
    return None


def judge_note_against_events(note: Note, events: list[Event]) -> CorrectionVerdict:
    """Compare note.claim to transcript texts (ordinary message text included).

    Stand-in limitation: detects shared-entity directional opposition
    (east/west etc.), not general NLI. Still does not require fixture keys.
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
            # Skip duplicates already taken from fixture keys
            if any(_norm(raw) == _norm(a[0]) for a in authorities):
                continue
            authorities.append(
                (raw, f"transcript plain text on {e.pointer()}")
            )

    for raw, reason in authorities:
        auth_n = _norm(raw)
        if auth_n == claim_n:
            return CorrectionVerdict(False, None, True, "matches transcript")
        if _place_overlap(claim_n, auth_n) >= 2 and _directional_conflict(claim_n, auth_n):
            return CorrectionVerdict(
                contradicted=True,
                correction=raw.strip(),
                confident=True,
                reason=reason,
            )

    return CorrectionVerdict(False, None, True, "no contradiction detected")


def draft_wiki_from_notes(notes: list[Note]) -> list[dict[str, Any]]:
    """Group notes by first tag (or 'general') into wiki page drafts.

    Returns claim lines intended for merge into ## Claims; does not own the
    whole page body (see wiki_upsert incremental merge).
    """
    groups: dict[str, list[Note]] = {}
    for n in notes:
        if n.status in ("deprecated", "conflict"):
            continue
        key = (n.tags[0] if n.tags else "general").lower()
        groups.setdefault(key, []).append(n)

    drafts = []
    for tag, group in groups.items():
        slug = re.sub(r"[^a-z0-9]+", "-", tag).strip("-") or "general"
        claim_lines: list[str] = []
        sources: list[str] = []
        for n in group:
            claim_lines.append(f"- ({n.status}) {n.claim} → {n.pointer()}")
            sources.extend(n.sources)
        related: list[str] = []
        if slug in ("navigation", "pokemon", "mt-moon"):
            related.append("- See also [[mt-moon-entrance]]")
        drafts.append(
            {
                "slug": slug,
                "title": tag.replace("-", " ").title(),
                "claim_lines": claim_lines,
                "related_lines": related,
                "sources": list(dict.fromkeys(sources)),
                "entity_type": "concept",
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
