"""D5: Fill gaps — repair broken wiki links when same document is confirmed.

Article (Figure 15): second dreaming pass repointed links from missing
escrow-agreement to buyer-form-escrow-agreement.

This MVP only repoints via confirmed aliases. It does NOT:
- use slug containment (avoids contract → contract-a false positives)
- create unsourced stub pages that pretend the gap is filled
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..wiki import WikiStore
from .standin import suggest_alias_repairs


@dataclass
class GapFillResult:
    broken_before: int = 0
    broken_after: int = 0
    repoints: list[tuple[str, str]] = field(default_factory=list)
    stubs_created: list[str] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)


def run_gap_fill(wiki: WikiStore, *, create_stubs: bool = False) -> GapFillResult:
    """Repoint confirmed aliases only. create_stubs is ignored (always False).

    Unresolved broken links remain listed in wiki/_graph/broken-links.json
    for a later dreaming pass or human/model to resolve with sources.
    """
    _ = create_stubs  # intentionally unused — no unsourced stubs
    result = GapFillResult()
    broken = wiki.broken_links()
    result.broken_before = len(broken)
    existing = {p.slug for p in wiki.list_pages()}

    repairs = suggest_alias_repairs(broken, existing)
    for old, new in repairs:
        n = wiki.rewrite_links(old, new)
        if n:
            result.repoints.append((old, new))

    broken_after = wiki.broken_links()
    result.broken_after = len(broken_after)
    result.unresolved = sorted({b["to"] for b in broken_after})
    result.stubs_created = []
    return result
