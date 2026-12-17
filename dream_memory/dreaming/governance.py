"""Multi-agent concurrent write governance (architecture R1–R4).

R1 Single entity → single page (entity-ownership map)
R2 Single writer or merge queue (owners / write_mode enforced)
R3 Verbatim retention for marked regions
R4 Atomic page locks (O_CREAT|O_EXCL) + base_hash compare-and-swap; never silent overwrite
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..paths import MemoryRoot
from ..wiki import WikiPage, WikiStore


class WriteConflictError(RuntimeError):
    """Raised when CAS fails or caller is not the page owner."""


class LockError(RuntimeError):
    """Raised when a page lock cannot be acquired."""


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class OwnershipRecord:
    entity: str
    page: str
    writer: str
    mode: str = "single_writer"
    verbatim_policy: str = "quote_only"


@dataclass
class LockHandle:
    slug: str
    owner: str
    token: str
    path: Path
    base_hash: str


@dataclass
class ApplyResult:
    ok: bool
    slug: str
    conflict: bool = False
    queued: bool = False
    reason: str = ""
    proposal_id: str = ""


def acquire_exclusive_lock_file(
    path: Path,
    payload: dict[str, Any],
    *,
    lease_seconds: float,
    agent_id: str,
    max_attempts: int = 40,
) -> dict[str, Any]:
    """Atomically create a lock file with O_CREAT|O_EXCL.

    Stale-lease reclaim: only unlink if the on-disk token still matches the
    expired record we observed (do not delete a newer holder lock).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    token = payload["token"]
    for _ in range(max_attempts):
        now = time.time()
        payload = dict(payload)
        payload["acquired_at"] = now
        payload["expires_at"] = now + lease_seconds
        data = (json.dumps(payload, indent=2) + "\n").encode("utf-8")
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            try:
                cur = json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                time.sleep(0.01)
                continue
            expires = float(cur.get("expires_at") or 0)
            cur_token = cur.get("token")
            if expires > now and cur.get("owner") != agent_id:
                raise LockError(f"locked by {cur.get('owner')}")
            if expires > now and cur.get("owner") == agent_id and cur_token:
                # Same agent still holds a live lock — treat as busy unless same token refresh
                raise LockError(f"locked by {agent_id}")
            # Stale: remove only if token unchanged
            try:
                if path.exists():
                    again = json.loads(path.read_text(encoding="utf-8"))
                    if again.get("token") == cur_token and float(again.get("expires_at") or 0) <= now:
                        path.unlink()
            except (json.JSONDecodeError, OSError):
                pass
            time.sleep(0.01)
            continue
        try:
            os.write(fd, data)
        finally:
            os.close(fd)
        return payload
    raise LockError(f"could not acquire lock {path}")


@dataclass
class Governance:
    root: MemoryRoot
    agent_id: str = "agent:local"
    lease_seconds: int = 60

    def __post_init__(self) -> None:
        self.root.ensure_layout()
        self.locks_dir.mkdir(parents=True, exist_ok=True)
        self.proposals_dir.mkdir(parents=True, exist_ok=True)
        self.coord_log.parent.mkdir(parents=True, exist_ok=True)
        if not self.ownership_path.exists():
            self.ownership_path.write_text("{}\n", encoding="utf-8")

    @property
    def ownership_path(self) -> Path:
        return self.root.meta / "entity-ownership.json"

    @property
    def locks_dir(self) -> Path:
        return self.root.dreaming / "locks"

    @property
    def proposals_dir(self) -> Path:
        return self.root.dream_queue / "proposals"

    @property
    def coord_log(self) -> Path:
        return self.root.dream_audits / "coord.jsonl"

    def load_ownership(self) -> dict[str, Any]:
        return json.loads(self.ownership_path.read_text(encoding="utf-8") or "{}")

    def save_ownership(self, data: dict[str, Any]) -> None:
        self.ownership_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def register_entity(
        self,
        entity: str,
        page: str,
        writer: str,
        *,
        mode: str = "single_writer",
        verbatim_policy: str = "quote_only",
    ) -> OwnershipRecord:
        data = self.load_ownership()
        for ent, rec in list(data.items()):
            if ent != entity and rec.get("page") == page and rec.get("mode") == "single_writer":
                if rec.get("writer") != writer:
                    raise WriteConflictError(
                        f"R1/R2: page {page!r} already owned by {rec.get('writer')}"
                    )
        data[entity] = {
            "entity": entity,
            "page": page,
            "writer": writer,
            "mode": mode,
            "verbatim_policy": verbatim_policy,
        }
        self.save_ownership(data)
        self._coord({"event": "register_entity", "entity": entity, "page": page, "writer": writer})
        return OwnershipRecord(entity, page, writer, mode, verbatim_policy)

    def owner_for_page(self, slug: str) -> OwnershipRecord | None:
        data = self.load_ownership()
        for rec in data.values():
            if rec.get("page") == slug:
                return OwnershipRecord(
                    entity=str(rec["entity"]),
                    page=str(rec["page"]),
                    writer=str(rec["writer"]),
                    mode=str(rec.get("mode") or "single_writer"),
                    verbatim_policy=str(rec.get("verbatim_policy") or "quote_only"),
                )
        return None

    def lock_path(self, slug: str) -> Path:
        safe = slug.replace("/", "_")
        return self.locks_dir / f"{safe}.lock"

    def acquire_lock(self, slug: str, *, base_hash: str = "") -> LockHandle:
        path = self.lock_path(slug)
        token = uuid.uuid4().hex
        payload = {
            "slug": slug,
            "owner": self.agent_id,
            "token": token,
            "base_hash": base_hash,
        }
        acquire_exclusive_lock_file(
            path, payload, lease_seconds=self.lease_seconds, agent_id=self.agent_id
        )
        return LockHandle(slug=slug, owner=self.agent_id, token=token, path=path, base_hash=base_hash)

    def release_lock(self, handle: LockHandle) -> None:
        if not handle.path.exists():
            return
        try:
            cur = json.loads(handle.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return
        if cur.get("token") == handle.token:
            try:
                handle.path.unlink()
            except OSError:
                pass

    def _coord(self, event: dict[str, Any]) -> None:
        event = dict(event)
        event["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        event["agent"] = self.agent_id
        with self.coord_log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")

    def check_verbatim(self, page_body: str, source_span: str) -> bool:
        def norm(s: str) -> str:
            return " ".join(s.lower().split())

        return norm(source_span) in norm(page_body)

    def enqueue_proposal(self, slug: str, body: str, *, base_hash: str, meta: dict | None = None) -> str:
        self.proposals_dir.mkdir(parents=True, exist_ok=True)
        pid = f"prop_{uuid.uuid4().hex[:10]}"
        path = self.proposals_dir / f"{pid}.json"
        path.write_text(
            json.dumps(
                {
                    "id": pid,
                    "slug": slug,
                    "body": body,
                    "base_hash": base_hash,
                    "from_agent": self.agent_id,
                    "meta": meta or {},
                    "status": "pending",
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        self._coord({"event": "patch_proposal", "id": pid, "slug": slug})
        return pid

    def apply_page_write(
        self,
        wiki: WikiStore,
        page: WikiPage,
        *,
        base_hash: str | None = None,
        verbatim_spans: list[str] | None = None,
        force_queue: bool = False,
    ) -> ApplyResult:
        """Write with R1–R4 enforcement. Never silently overwrite a newer body."""
        slug = page.slug
        existing = wiki.get(slug)
        current_text = existing.to_markdown() if existing else ""
        pre_hash = content_hash(current_text)
        # Expected basis: caller base_hash, or the content we observed before locking.
        expected = base_hash if base_hash is not None else pre_hash

        owners = list(page.owners or (existing.owners if existing else []) or [])
        write_mode = page.write_mode or (existing.write_mode if existing else "single_writer")
        ownership = self.owner_for_page(slug)
        if ownership:
            owners = [ownership.writer]
            write_mode = ownership.mode

        is_owner = (not owners) or (self.agent_id in owners) or (self.agent_id == "dream:wiki_upsert")

        if write_mode == "single_writer" and owners and not is_owner:
            pid = self.enqueue_proposal(
                slug, page.to_markdown(), base_hash=pre_hash, meta={"reason": "not_owner"}
            )
            return ApplyResult(
                ok=False, slug=slug, queued=True,
                reason=f"R2: {self.agent_id} is not owner {owners}; queued proposal",
                proposal_id=pid,
            )

        if force_queue:
            pid = self.enqueue_proposal(slug, page.to_markdown(), base_hash=pre_hash)
            return ApplyResult(ok=False, slug=slug, queued=True, reason="forced queue", proposal_id=pid)

        if existing and base_hash is not None and expected != pre_hash:
            pid = self.enqueue_proposal(
                slug, page.to_markdown(), base_hash=pre_hash,
                meta={"reason": "cas_conflict", "expected": expected, "actual": pre_hash},
            )
            self._coord({"event": "cas_conflict", "slug": slug, "expected": expected, "actual": pre_hash, "proposal": pid})
            return ApplyResult(
                ok=False, slug=slug, conflict=True, queued=True,
                reason="R4: base_hash mismatch; refused silent overwrite",
                proposal_id=pid,
            )

        for span in verbatim_spans or []:
            if span and not self.check_verbatim(page.body, span):
                raise WriteConflictError(f"R3 verbatim check failed for span: {span[:80]!r}")

        try:
            handle = self.acquire_lock(slug, base_hash=pre_hash)
        except LockError as exc:
            pid = self.enqueue_proposal(
                slug, page.to_markdown(), base_hash=pre_hash,
                meta={"reason": "lock_busy", "error": str(exc)},
            )
            return ApplyResult(
                ok=False, slug=slug, conflict=True, queued=True,
                reason=f"R4: lock busy; queued ({exc})",
                proposal_id=pid,
            )

        try:
            existing2 = wiki.get(slug)
            text2 = existing2.to_markdown() if existing2 else ""
            hash2 = content_hash(text2)
            # ALWAYS compare under lock — even when caller omitted base_hash.
            if existing2 and hash2 != expected:
                pid = self.enqueue_proposal(
                    slug, page.to_markdown(), base_hash=hash2,
                    meta={"reason": "cas_conflict_under_lock", "expected": expected, "actual": hash2},
                )
                self._coord({"event": "cas_conflict_under_lock", "slug": slug, "expected": expected, "actual": hash2, "proposal": pid})
                return ApplyResult(
                    ok=False, slug=slug, conflict=True, queued=True,
                    reason="R4: CAS failed under lock; refused stale overwrite",
                    proposal_id=pid,
                )
            if not page.owners and owners:
                page.owners = owners
            if not page.write_mode:
                page.write_mode = write_mode
            wiki.upsert(page, writer=self.agent_id)
            self._coord({"event": "page_write", "slug": slug, "hash": content_hash(page.to_markdown())})
            return ApplyResult(ok=True, slug=slug, reason="written")
        finally:
            self.release_lock(handle)

    def merge_pending_proposals(self, wiki: WikiStore, *, coordinator: str = "agent:coordinator") -> list[dict]:
        results = []
        for path in sorted(self.proposals_dir.glob("prop_*.json")):
            prop = json.loads(path.read_text(encoding="utf-8"))
            if prop.get("status") != "pending":
                continue
            slug = prop["slug"]
            existing = wiki.get(slug)
            incoming_body = prop.get("body") or ""
            from .. import frontmatter as fm
            try:
                _, body = fm.parse(incoming_body)
            except Exception:
                body = incoming_body
            if existing:
                marker = f"## Conflict proposal {prop['id']}"
                if marker not in existing.body:
                    existing.body = existing.body.rstrip() + f"\n\n{marker}\n\n{body}\n"
                    handle = self.acquire_lock(slug, base_hash=content_hash(existing.to_markdown()))
                    try:
                        wiki.upsert(existing, writer=self.agent_id)
                    finally:
                        self.release_lock(handle)
                prop["status"] = "merged_as_discussion"
            else:
                try:
                    page = WikiPage.from_markdown(incoming_body)
                    page.slug = slug
                except Exception:
                    page = WikiPage(slug=slug, title=slug, body=body, owners=[coordinator])
                wiki.upsert(page, writer=self.agent_id)
                prop["status"] = "applied"
            path.write_text(json.dumps(prop, indent=2) + "\n", encoding="utf-8")
            self._coord({"event": "merge_proposal", "id": prop["id"], "status": prop["status"]})
            results.append(prop)
        return results
