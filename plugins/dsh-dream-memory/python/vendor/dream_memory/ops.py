"""Shared memory operations for every harness.

The DeepSeek plugin bridge, the command line, and the MCP server all call
these functions. Harness adapters must not grow a second copy of the engine.
"""

from __future__ import annotations

import os
import sys
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from .dreaming import run_dreaming
from .dreaming.rollback import list_snapshots, rollback_from_snapshot
from .dreaming.scheduler import DreamScheduler
from .injected import InjectedStore
from .notes import NoteStore
from .paths import MemoryRoot
from .session import Session
from .transcripts import TranscriptStore
from .wiki import WikiStore


def plain(x: Any) -> Any:
    if is_dataclass(x) and not isinstance(x, type):
        return {k: plain(v) for k, v in asdict(x).items()}
    if isinstance(x, dict):
        return {k: plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [plain(v) for v in x]
    if isinstance(x, Path):
        return str(x)
    return x


def default_root_path() -> str:
    env = os.environ.get("DREAM_MEMORY_ROOT", "").strip()
    if env:
        return str(Path(env).expanduser())
    return str(Path.home() / ".dream-memory")


def memory_root(args: dict | None = None) -> MemoryRoot:
    raw = (args or {}).get("root") or default_root_path()
    mr = MemoryRoot(Path(str(raw)).expanduser())
    mr.ensure_layout()
    return mr


def session_id(args: dict | None, default: str = "harness") -> str:
    sid = str((args or {}).get("session_id") or default)
    cleaned = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in sid)
    return cleaned or default


def _str_list(value: Any) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        return [value]
    return [str(item) for item in value]


def op_ping(args: dict) -> dict:
    import dream_memory

    return {"dream_memory_version": dream_memory.__version__, "python": sys.version.split()[0]}


def op_init(args: dict) -> dict:
    mr = memory_root(args)
    return {"root": str(mr.root), "memory_md": str(mr.memory_md)}


def op_log(args: dict) -> dict:
    mr = memory_root(args)
    content = args.get("content")
    if not isinstance(content, dict):
        content = {"text": str(args.get("content", args.get("text", "")))}
    evt = TranscriptStore(mr).append(
        session_id(args),
        actor=str(args.get("actor") or "system"),
        type=str(args.get("type") or "message"),
        content=content,
    )
    return {"event_id": evt.event_id, "pointer": evt.pointer()}


def op_log_batch(args: dict) -> dict:
    mr = memory_root(args)
    store = TranscriptStore(mr)
    out = []
    for event in args.get("events") or []:
        content = event.get("content")
        if not isinstance(content, dict):
            content = {"text": str(event.get("content", ""))}
        evt = store.append(
            session_id({"session_id": event.get("session_id") or args.get("session_id")}),
            actor=str(event.get("actor") or "system"),
            type=str(event.get("type") or "message"),
            content=content,
        )
        out.append(evt.pointer())
    return {"pointers": out}


def op_injected(args: dict) -> dict:
    mr = memory_root(args)
    load = InjectedStore(mr).load_for_session()
    return {"text": load.text, "lines": load.lines, "bytes": load.bytes, "truncated": load.truncated}


def op_search(args: dict) -> dict:
    mr = memory_root(args)
    query = str(args.get("query") or "")
    k = int(args.get("k") or 5)
    layers = args.get("layers") or ["transcripts", "notes", "wiki"]
    out: dict[str, Any] = {}
    if "transcripts" in layers:
        out["transcripts"] = TranscriptStore(mr).search(query, k=k)
    if "notes" in layers:
        out["notes"] = NoteStore(mr).search(query, k=k)
    if "wiki" in layers:
        out["wiki"] = WikiStore(mr).search(query, k=k)
    return out


def op_note_write(args: dict) -> dict:
    mr = memory_root(args)
    session = Session.start(mr, session_id(args))
    try:
        note = session.note_draft(
            title=str(args.get("title") or ""),
            claim=str(args.get("claim") or ""),
            kind=str(args.get("kind") or "fact"),
            status=str(args.get("status") or "hypothesis"),
            sources=_str_list(args.get("sources")),
            tags=_str_list(args.get("tags")) or [],
            scope=str(args.get("scope") or "task"),
        )
        committed = bool(args.get("commit", True))
        if committed:
            note = session.note_commit(note.id)
    finally:
        session.close()
    return {
        "note_id": note.id,
        "pointer": note.pointer(),
        "status": note.status,
        "committed": committed,
    }


def op_note_commit(args: dict) -> dict:
    mr = memory_root(args)
    session = Session.start(mr, session_id(args))
    try:
        note = session.note_commit(str(args.get("note_id")))
    finally:
        session.close()
    return {"note_id": note.id, "status": note.status}


def op_read(args: dict) -> dict:
    mr = memory_root(args)
    pointer = str(args.get("pointer") or "")
    if pointer.startswith("transcript:"):
        event = TranscriptStore(mr).resolve_pointer(pointer)
        return {"found": event is not None, "event": plain(event) if event else None}
    if pointer.startswith("notes:"):
        note = NoteStore(mr).get(pointer.split(":", 1)[1])
        return {"found": note is not None, "markdown": note.to_markdown() if note else None}
    if pointer.startswith("wiki:"):
        slug = pointer.split(":", 1)[1].removeprefix("pages/")
        page = WikiStore(mr).get(slug)
        return {"found": page is not None, "markdown": page.to_markdown() if page else None}
    raise ValueError(f"unknown pointer: {pointer}")


def op_dream(args: dict) -> dict:
    mr = memory_root(args)
    report = run_dreaming(
        str(mr.root),
        goals=_str_list(args.get("goals")) or None,
        run_prune_pass=bool(args.get("prune", False)),
    )
    return {
        "run_id": report.run_id,
        "audit_path": report.audit_path,
        "snapshot_dir": report.snapshot_dir,
        "correct": report.correct,
        "promote": report.promote,
        "goal_evolve": report.goal_evolve,
    }


def op_schedule(args: dict) -> dict:
    mr = memory_root(args)
    sched = DreamScheduler(mr, idle_seconds=float(args.get("idle_seconds") or 300))
    mode = str(args.get("mode") or "idle")
    goals = _str_list(args.get("goals")) or None
    if mode == "idle":
        if args.get("touch"):
            sched.touch_activity()
        res = sched.trigger_idle(goals=goals)
    elif mode == "scheduled":
        res = sched.trigger_scheduled(goals=goals)
    else:
        res = sched.trigger_event(str(args.get("event_kind") or "manual"), goals=goals)
    return {
        "triggered": res.triggered,
        "skipped": res.skipped,
        "reason": res.reason,
        "run_id": res.run_id,
    }


def op_touch(args: dict) -> dict:
    mr = memory_root(args)
    DreamScheduler(mr).touch_activity()
    return {"touched": True}


def op_rollback(args: dict) -> dict:
    mr = memory_root(args)
    if args.get("list") or not args.get("snapshot"):
        return {"snapshots": list(list_snapshots(str(mr.root)))}
    return plain(rollback_from_snapshot(str(mr.root), str(args.get("snapshot"))))


OPS = {
    "ping": op_ping,
    "init": op_init,
    "log": op_log,
    "log_batch": op_log_batch,
    "injected": op_injected,
    "search": op_search,
    "note_write": op_note_write,
    "note_commit": op_note_commit,
    "read": op_read,
    "dream": op_dream,
    "schedule": op_schedule,
    "touch": op_touch,
    "rollback": op_rollback,
}


def run_op(name: str, args: dict | None = None) -> Any:
    if name not in OPS:
        known = ", ".join(sorted(OPS))
        raise ValueError(f"unknown op {name!r}; choose one of {known}")
    return plain(OPS[name](dict(args or {})))
