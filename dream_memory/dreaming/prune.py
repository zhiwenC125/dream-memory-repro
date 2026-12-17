"""Wiki prune: archive or delete stale pages/claims with an audit record."""

from __future__ import annotations

import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..paths import MemoryRoot
from ..wiki import WikiStore

CLAIMS_START = "<!-- dream:claims -->"
CLAIMS_END = "<!-- /dream:claims -->"


@dataclass
class PruneResult:
    archived_pages: list[str] = field(default_factory=list)
    deleted_pages: list[str] = field(default_factory=list)
    pruned_claims: list[dict] = field(default_factory=list)
    audit_path: str = ""


def _archive_dir(root: MemoryRoot) -> Path:
    d = root.wiki / "_archive"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _is_stale_page(body: str, sources: list[str], *, require_sources: bool) -> bool:
    if "<!-- dream:stale -->" in body or "status: stale" in body.lower():
        return True
    if require_sources and not sources:
        if "Maintained incrementally by Dreaming" in body and CLAIMS_START in body:
            inner = body.split(CLAIMS_START, 1)[1].split(CLAIMS_END, 1)[0]
            claims = [ln for ln in inner.splitlines() if ln.strip().startswith("-")]
            if not claims:
                return True
    return False


def _prune_deprecated_claims(body: str) -> tuple[str, list[str]]:
    """Remove claim lines marked (deprecated) or (conflict) inside claims region."""
    removed: list[str] = []
    if CLAIMS_START not in body or CLAIMS_END not in body:
        return body, removed
    pre, rest = body.split(CLAIMS_START, 1)
    inner, post = rest.split(CLAIMS_END, 1)
    new_inner_lines: list[str] = []
    for ln in inner.splitlines():
        low = ln.lower()
        if ln.strip().startswith("-") and (
            "(deprecated)" in low or "(conflict)" in low or "<!-- prune -->" in low
        ):
            removed.append(ln.strip())
        else:
            new_inner_lines.append(ln)
    new_inner = "\n".join(new_inner_lines)
    if new_inner_lines:
        if not new_inner.startswith("\n"):
            new_inner = "\n" + new_inner
        if not new_inner.endswith("\n"):
            new_inner = new_inner + "\n"
    else:
        new_inner = "\n"
    return pre + CLAIMS_START + new_inner + CLAIMS_END + post, removed


def run_prune(

    root: MemoryRoot | str,
    *,
    delete: bool = False,
    require_sources_for_keep: bool = False,
) -> PruneResult:
    """Archive (default) or delete stale wiki pages; prune deprecated claims.

Orphan/no-source archive is opt-in via require_sources_for_keep=True because
aggressive orphan deletion can remove intentional manual pages that omit sources.
Dreaming does not enable orphan prune by default. Always refreshes the link graph.
Manual body retention does not depend on any marker word.
"""
    mr = root if isinstance(root, MemoryRoot) else MemoryRoot(root)
    mr.ensure_layout()
    wiki = WikiStore(mr)
    result = PruneResult()
    archive = _archive_dir(mr)
    run_id = f"prune_{time.strftime('%Y%m%dT%H%M%S')}"

    for page in list(wiki.list_pages()):
        body2, removed = _prune_deprecated_claims(page.body)
        if removed:
            page.body = body2
            wiki.upsert(page, writer='dream:wiki_upsert')
            for r in removed:
                result.pruned_claims.append({"slug": page.slug, "claim": r})

        page = wiki.get(page.slug) or page
        if _is_stale_page(page.body, page.sources, require_sources=require_sources_for_keep):
            src = wiki.page_path(page.slug)
            if delete:
                if src.exists():
                    src.unlink()
                result.deleted_pages.append(page.slug)
            else:
                dest = archive / f"{run_id}_{page.slug}.md"
                if src.exists():
                    shutil.copy2(src, dest)
                    src.unlink()
                result.archived_pages.append(page.slug)
            wiki._refresh_graph()

    audit = {
        "run_id": run_id,
        "archived_pages": result.archived_pages,
        "deleted_pages": result.deleted_pages,
        "pruned_claims": result.pruned_claims,
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    audit_path = mr.dream_audits / f"{run_id}.json"
    audit_path.write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    result.audit_path = str(audit_path)
    return result
