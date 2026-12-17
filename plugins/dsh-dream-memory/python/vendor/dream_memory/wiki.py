"""L2: Wiki pages + link graph.

Dreaming builds/updates pages and repairs broken links (article: second
dreaming pass can repoint missing pages and add index pages).
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import frontmatter
from .paths import MemoryRoot


class WikiWriteDenied(RuntimeError):
    """Raised when owners/write_mode blocks a write."""


WIKILINK_RE = re.compile(r"\[\[([^\]]+)\]\]")


@dataclass
class WikiPage:
    slug: str
    title: str
    body: str
    sources: list[str] = field(default_factory=list)
    entity_type: str = "concept"
    owners: list[str] = field(default_factory=list)
    write_mode: str = "single_writer"
    id: str = ""
    path: Path | None = None

    def pointer(self) -> str:
        return f"wiki:pages/{self.slug}"

    def to_markdown(self) -> str:
        meta = {
            "id": self.id or f"wiki_{self.slug.replace('-', '_')}",
            "slug": self.slug,
            "title": self.title,
            "entity_type": self.entity_type,
            "owners": list(self.owners),
            "write_mode": self.write_mode,
            "sources": list(self.sources),
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        return frontmatter.dump(meta, self.body if self.body.endswith("\n") else self.body + "\n")

    @classmethod
    def from_markdown(cls, text: str, path: Path | None = None) -> "WikiPage":
        meta, body = frontmatter.parse(text)
        return cls(
            slug=str(meta.get("slug") or (path.stem if path else "")),
            title=str(meta.get("title") or ""),
            body=body,
            sources=list(meta.get("sources") or []),
            entity_type=str(meta.get("entity_type") or "concept"),
            owners=list(meta.get("owners") or []),
            write_mode=str(meta.get("write_mode") or "single_writer"),
            id=str(meta.get("id") or ""),
            path=path,
        )

    def outbound_links(self) -> list[str]:
        return WIKILINK_RE.findall(self.body)


class WikiStore:
    def __init__(self, root: MemoryRoot):
        self.root = root
        self.root.ensure_layout()

    def page_path(self, slug: str) -> Path:
        return self.root.wiki_pages / f"{slug}.md"

    def upsert(self, page: WikiPage, *, writer: str | None = None) -> WikiPage:
        """Write a page. Enforces owners / write_mode when an existing page sets them.

        Omitting writer does NOT grant ownership. When an existing page has
        owners and write_mode=single_writer, the caller must pass an allowed
        writer explicitly (dreaming passes writer='dream:wiki_upsert').
        """
        existing = self.get(page.slug)
        if existing:
            owners = list(existing.owners or [])
            mode = existing.write_mode or "single_writer"
            if mode == "single_writer" and owners:
                if writer is None:
                    raise WikiWriteDenied(
                        f"write_mode=single_writer owners={owners} "
                        f"requires explicit writer= (omitting writer is not allowed)"
                    )
                allowed = set(owners) | {"dream:wiki_upsert", "agent:coordinator"}
                if writer not in allowed:
                    raise WikiWriteDenied(
                        f"write_mode=single_writer owners={owners} "
                        f"denied writer={writer!r} for page {page.slug!r}"
                    )
            if not page.owners and owners:
                page.owners = owners
            if not page.write_mode:
                page.write_mode = mode
        path = self.page_path(page.slug)
        path.write_text(page.to_markdown(), encoding="utf-8")
        page.path = path
        self._refresh_graph()
        self._update_index_link(page)
        return page

    def get(self, slug: str) -> WikiPage | None:
        path = self.page_path(slug)
        if not path.exists():
            return None
        return WikiPage.from_markdown(path.read_text(encoding="utf-8"), path=path)

    def list_pages(self) -> list[WikiPage]:
        pages = []
        for path in sorted(self.root.wiki_pages.glob("*.md")):
            pages.append(WikiPage.from_markdown(path.read_text(encoding="utf-8"), path=path))
        return pages

    def _update_index_link(self, page: WikiPage) -> None:
        idx = self.root.wiki_index
        text = idx.read_text(encoding="utf-8") if idx.exists() else "# Wiki Index\n\n"
        link = f"- [[{page.slug}]] — {page.title}"
        if f"[[{page.slug}]]" not in text:
            if not text.endswith("\n"):
                text += "\n"
            text += link + "\n"
            idx.write_text(text, encoding="utf-8")

    def _refresh_graph(self) -> None:
        links = []
        broken = []
        existing = {p.slug for p in self.list_pages()}
        # index.md may also link
        all_docs: list[tuple[str, str]] = [(p.slug, p.body) for p in self.list_pages()]
        if self.root.wiki_index.exists():
            all_docs.append(("index", self.root.wiki_index.read_text(encoding="utf-8")))
        for src, body in all_docs:
            for target in WIKILINK_RE.findall(body):
                target_slug = target.split("|")[0].strip()
                links.append({"from": src, "to": target_slug, "kind": "related"})
                if target_slug not in existing and target_slug != "index":
                    # index is a special file, not under pages/
                    if target_slug == "index" or (self.root.wiki / f"{target_slug}.md").exists():
                        continue
                    broken.append({"from": src, "to": target_slug})
        self.root.wiki_links.write_text(json.dumps(links, indent=2) + "\n", encoding="utf-8")
        self.root.wiki_broken.write_text(json.dumps(broken, indent=2) + "\n", encoding="utf-8")

    def broken_links(self) -> list[dict[str, str]]:
        self._refresh_graph()
        return json.loads(self.root.wiki_broken.read_text(encoding="utf-8"))

    def rewrite_links(self, old_slug: str, new_slug: str) -> int:
        """Repoint [[old_slug]] → [[new_slug]] across wiki (gap-fill style)."""
        n = 0
        paths = list(self.root.wiki_pages.glob("*.md")) + [self.root.wiki_index]
        for path in paths:
            if not path.exists():
                continue
            text = path.read_text(encoding="utf-8")
            new_text, count = re.subn(
                rf"\[\[{re.escape(old_slug)}(\|[^\]]+)?\]\]",
                lambda m: f"[[{new_slug}{m.group(1) or ''}]]",
                text,
            )
            if count:
                path.write_text(new_text, encoding="utf-8")
                n += count
        self._refresh_graph()
        return n

    def search(self, query: str, k: int = 8) -> list[dict[str, Any]]:
        q = query.lower().strip()
        hits = []
        for page in self.list_pages():
            blob = f"{page.title}\n{page.body}".lower()
            if q and q not in blob:
                continue
            hits.append(
                {
                    "pointer": page.pointer(),
                    "slug": page.slug,
                    "title": page.title,
                    "snippet": page.body[:200].replace("\n", " "),
                }
            )
            if len(hits) >= k:
                break
        return hits
