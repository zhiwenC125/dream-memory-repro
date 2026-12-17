#!/usr/bin/env python3
"""JSON bridge between the dsh-dream-memory plugin (Node) and dream_memory (Python).

Protocol: argv[1] = operation name, stdin = JSON object of arguments.
stdout = one JSON object {"ok": true, "result": ...} or {"ok": false, "error": "..."}.

This file only imports the public dream_memory API; it does not modify it.
The dream_memory package is located via DREAM_MEMORY_PY_PATH, or an installed
dream-memory package, or a vendored copy next to this file (python/vendor).
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, is_dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _setup_path() -> None:
    candidates = []
    env = os.environ.get("DREAM_MEMORY_PY_PATH", "").strip()
    if env:
        candidates.append(Path(env))
    candidates.append(HERE / "vendor")
    for c in candidates:
        if (c / "dream_memory" / "__init__.py").exists():
            sys.path.insert(0, str(c))
            return


_setup_path()

from dream_memory.dreaming import run_dreaming  # noqa: E402
from dream_memory.dreaming.rollback import list_snapshots, rollback_from_snapshot  # noqa: E402
from dream_memory.dreaming.scheduler import DreamScheduler  # noqa: E402
from dream_memory.injected import InjectedStore  # noqa: E402
from dream_memory.notes import NoteStore  # noqa: E402
from dream_memory.paths import MemoryRoot  # noqa: E402
from dream_memory.session import Session  # noqa: E402
from dream_memory.transcripts import TranscriptStore  # noqa: E402
from dream_memory.wiki import WikiStore  # noqa: E402


def _plain(x):
    if is_dataclass(x) and not isinstance(x, type):
        return {k: _plain(v) for k, v in asdict(x).items()}
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    if isinstance(x, Path):
        return str(x)
    return x


def _root(args) -> MemoryRoot:
    root = args.get("root")
    if not root:
        raise ValueError("root is required")
    mr = MemoryRoot(root)
    mr.ensure_layout()
    return mr


def _sid(args) -> str:
    sid = str(args.get("session_id") or "dsh_default")
    # keep file names safe
    return "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in sid)


def op_ping(args):
    import dream_memory
    return {"dream_memory_version": dream_memory.__version__, "python": sys.version.split()[0]}


def op_init(args):
    mr = _root(args)
    return {"root": str(mr.root), "memory_md": str(mr.memory_md)}


def op_log(args):
    mr = _root(args)
    evt = TranscriptStore(mr).append(
        _sid(args),
        actor=str(args.get("actor") or "system"),
        type=str(args.get("type") or "message"),
        content=args.get("content") if isinstance(args.get("content"), dict) else {"text": str(args.get("content", ""))},
    )
    return {"event_id": evt.event_id, "pointer": evt.pointer()}


def op_log_batch(args):
    mr = _root(args)
    store = TranscriptStore(mr)
    out = []
    for e in args.get("events") or []:
        evt = store.append(
            _sid({"session_id": e.get("session_id") or args.get("session_id")}),
            actor=str(e.get("actor") or "system"),
            type=str(e.get("type") or "message"),
            content=e.get("content") if isinstance(e.get("content"), dict) else {"text": str(e.get("content", ""))},
        )
        out.append(evt.pointer())
    return {"pointers": out}


def op_injected(args):
    mr = _root(args)
    load = InjectedStore(mr).load_for_session()
    return {"text": load.text, "lines": load.lines, "bytes": load.bytes, "truncated": load.truncated}


def op_search(args):
    mr = _root(args)
    q = str(args.get("query") or "")
    k = int(args.get("k") or 5)
    layers = args.get("layers") or ["transcripts", "notes", "wiki"]
    out = {}
    if "transcripts" in layers:
        out["transcripts"] = TranscriptStore(mr).search(q, k=k)
    if "notes" in layers:
        out["notes"] = NoteStore(mr).search(q, k=k)
    if "wiki" in layers:
        out["wiki"] = WikiStore(mr).search(q, k=k)
    return out


def op_note_write(args):
    mr = _root(args)
    s = Session.start(mr, _sid(args))
    try:
        sources = args.get("sources")
        note = s.note_draft(
            title=str(args.get("title") or ""),
            claim=str(args.get("claim") or ""),
            kind=str(args.get("kind") or "fact"),
            status=str(args.get("status") or "hypothesis"),
            sources=list(sources) if sources is not None else None,
            tags=list(args.get("tags") or []),
            scope=str(args.get("scope") or "task"),
        )
        committed = bool(args.get("commit", True))
        if committed:
            note = s.note_commit(note.id)
    finally:
        s.close()
    return {"note_id": note.id, "pointer": note.pointer(), "status": note.status, "committed": committed}


def op_note_commit(args):
    mr = _root(args)
    s = Session.start(mr, _sid(args))
    try:
        note = s.note_commit(str(args.get("note_id")))
    finally:
        s.close()
    return {"note_id": note.id, "status": note.status}


def op_read(args):
    mr = _root(args)
    ptr = str(args.get("pointer") or "")
    if ptr.startswith("transcript:"):
        evt = TranscriptStore(mr).resolve_pointer(ptr)
        return {"found": evt is not None, "event": _plain(evt) if evt else None}
    if ptr.startswith("notes:"):
        n = NoteStore(mr).get(ptr.split(":", 1)[1])
        return {"found": n is not None, "markdown": n.to_markdown() if n else None}
    if ptr.startswith("wiki:"):
        slug = ptr.split(":", 1)[1].removeprefix("pages/")
        p = WikiStore(mr).get(slug)
        return {"found": p is not None, "markdown": p.to_markdown() if p else None}
    raise ValueError(f"unknown pointer: {ptr}")


def op_dream(args):
    mr = _root(args)
    rep = run_dreaming(str(mr.root), goals=list(args.get("goals") or []) or None,
                       run_prune_pass=bool(args.get("prune", False)))
    return {"run_id": rep.run_id, "audit_path": rep.audit_path, "snapshot_dir": rep.snapshot_dir,
            "correct": rep.correct, "promote": rep.promote, "goal_evolve": rep.goal_evolve}


def op_schedule(args):
    mr = _root(args)
    sched = DreamScheduler(mr, idle_seconds=float(args.get("idle_seconds") or 300))
    mode = str(args.get("mode") or "idle")
    if mode == "idle":
        if args.get("touch"):
            sched.touch_activity()
        res = sched.trigger_idle(goals=list(args.get("goals") or []) or None)
    elif mode == "scheduled":
        res = sched.trigger_scheduled(goals=list(args.get("goals") or []) or None)
    else:
        res = sched.trigger_event(str(args.get("event_kind") or "manual"), goals=list(args.get("goals") or []) or None)
    return {"triggered": res.triggered, "skipped": res.skipped, "reason": res.reason, "run_id": res.run_id}


def op_touch(args):
    mr = _root(args)
    DreamScheduler(mr).touch_activity()
    return {"touched": True}


def op_rollback(args):
    mr = _root(args)
    if args.get("list") or not args.get("snapshot"):
        return {"snapshots": list(list_snapshots(str(mr.root)))}
    res = rollback_from_snapshot(str(mr.root), str(args.get("snapshot")))
    return _plain(res)


OPS = {name[3:]: fn for name, fn in list(globals().items()) if name.startswith("op_")}


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] not in OPS:
        print(json.dumps({"ok": False, "error": f"unknown op; choose one of {sorted(OPS)}"}))
        return 2
    raw = sys.stdin.read()
    try:
        args = json.loads(raw) if raw.strip() else {}
        result = OPS[sys.argv[1]](args)
        print(json.dumps({"ok": True, "result": _plain(result)}, ensure_ascii=False, default=str))
        return 0
    except Exception as exc:  # report to the plugin, never crash silently
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
