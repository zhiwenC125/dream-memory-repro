"""Command-line entry for dream-memory.

Usage:
  python -m dream_memory search --query TEXT [--root PATH]
  python -m dream_memory read --pointer POINTER [--root PATH]
  python -m dream_memory note --title TITLE --claim TEXT [--root PATH]
  python -m dream_memory log --text TEXT [--root PATH]
  python -m dream_memory injected [--root PATH]
  python -m dream_memory mcp [--root PATH]
  python -m dream_memory install opencode|agy|claude|codex|pi|dsh|any|all
  python -m dream_memory dream --root PATH
  python -m dream_memory rollback --root PATH --snapshot ID
  python -m dream_memory prune --root PATH
  python -m dream_memory schedule idle|scheduled|event --root PATH
  python -m dream_memory d4 --root PATH [--apply] [--rebuild]
  python -m dream_memory index --root PATH
"""

from __future__ import annotations

import argparse
import json
import sys

from .dreaming import run_dreaming
from .dreaming.goal_evolve import append_failure, run_goal_evolve
from .dreaming.prune import run_prune
from .dreaming.rollback import list_snapshots, rollback_from_snapshot
from .dreaming.scheduler import DreamScheduler
from .ops import run_op
from .paths import MemoryRoot
from .vector_index import VectorIndex


def _root_kwargs(args: argparse.Namespace) -> dict:
    return {"root": args.root} if getattr(args, "root", None) else {}


def _print_op(name: str, args: dict) -> int:
    print(json.dumps(run_op(name, args), indent=2, ensure_ascii=False, default=str))
    return 0


def _cmd_search(args: argparse.Namespace) -> int:
    return _print_op("search", {**_root_kwargs(args), "query": args.query, "k": args.k})


def _cmd_read(args: argparse.Namespace) -> int:
    return _print_op("read", {**_root_kwargs(args), "pointer": args.pointer})


def _cmd_note(args: argparse.Namespace) -> int:
    payload = {
        **_root_kwargs(args),
        "title": args.title,
        "claim": args.claim,
        "kind": args.kind,
        "status": args.status,
        "commit": not args.no_commit,
        "session_id": args.session_id,
    }
    if args.tag:
        payload["tags"] = args.tag
    if args.source:
        payload["sources"] = args.source
    return _print_op("note_write", payload)


def _cmd_log(args: argparse.Namespace) -> int:
    return _print_op("log", {
        **_root_kwargs(args),
        "session_id": args.session_id,
        "actor": args.actor,
        "type": "message",
        "content": {"text": args.text},
    })


def _cmd_injected(args: argparse.Namespace) -> int:
    return _print_op("injected", _root_kwargs(args))


def _cmd_mcp(args: argparse.Namespace) -> int:
    from .mcp_server import main as mcp_main

    argv = ["--root", args.root] if args.root else []
    return mcp_main(argv)


def _cmd_install(args: argparse.Namespace) -> int:
    from .install_harness import main as install_main

    argv = [args.harness]
    if args.dry_run:
        argv.append("--dry-run")
    if args.root:
        argv.extend(["--root", args.root])
    if args.home:
        argv.extend(["--home", args.home])
    if args.no_skill:
        argv.append("--no-skill")
    return install_main(argv)


def _cmd_dream(args: argparse.Namespace) -> int:
    report = run_dreaming(
        args.root,
        goals=args.goal or None,
        run_d4=not args.no_d4,
        d4_auto_apply=args.d4_apply,
        d4_rebuild=args.d4_rebuild,
        run_prune_pass=args.prune,
    )
    print(json.dumps({
        "run_id": report.run_id,
        "audit_path": report.audit_path,
        "snapshot_dir": report.snapshot_dir,
        "correct": report.correct,
        "promote": report.promote,
        "goal_evolve": report.goal_evolve,
    }, indent=2))
    return 0


def _cmd_rollback(args: argparse.Namespace) -> int:
    if args.list:
        for s in list_snapshots(args.root):
            print(s)
        return 0
    if not args.snapshot:
        print("error: --snapshot ID required (or --list)", file=sys.stderr)
        return 2
    res = rollback_from_snapshot(args.root, args.snapshot)
    print(json.dumps(res.__dict__, indent=2))
    return 0 if res.ok else 1


def _cmd_prune(args: argparse.Namespace) -> int:
    res = run_prune(args.root, delete=args.delete)
    print(json.dumps(res.__dict__, indent=2))
    return 0


def _cmd_schedule(args: argparse.Namespace) -> int:
    root = MemoryRoot(args.root)
    sched = DreamScheduler(root, idle_seconds=args.idle_seconds)
    if args.mode == "idle":
        if args.touch:
            sched.touch_activity()
        res = sched.trigger_idle(goals=args.goal or None)
    elif args.mode == "scheduled":
        res = sched.trigger_scheduled(goals=args.goal or None)
    else:
        res = sched.trigger_event(args.event_kind or "manual", goals=args.goal or None)
    out = {
        "triggered": res.triggered,
        "skipped": res.skipped,
        "reason": res.reason,
        "run_id": res.run_id,
        "report": res.report,
    }
    print(json.dumps(out, indent=2))
    return 0 if res.triggered or res.skipped else 1


def _cmd_d4(args: argparse.Namespace) -> int:
    if args.failure_json:
        append_failure(MemoryRoot(args.root), json.loads(args.failure_json))
    res = run_goal_evolve(args.root, auto_apply=args.apply, rebuild=args.rebuild)
    print(json.dumps(res.__dict__, indent=2))
    return 0


def _cmd_index(args: argparse.Namespace) -> int:
    root = MemoryRoot(args.root)
    root.ensure_layout()
    idx = VectorIndex(root=root)
    n = idx.rebuild_from_memory_root(root)
    hits = idx.search(args.query, k=args.k) if args.query else []
    print(json.dumps({
        "docs": n,
        "path": str(idx.path),
        "hits": [h.__dict__ for h in hits],
        "boundary": "stdlib TF-IDF bag-of-words; not neural embeddings",
    }, indent=2))
    return 0


def _add_optional_root(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--root", default="", help="Memory directory. Default: $DREAM_MEMORY_ROOT or ~/.dream-memory")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="memory-dream",
        description="Dream memory reproduction CLI (not Claude Code source). Shared by every harness.",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    search = sub.add_parser("search", help="Search transcripts, notes, and wiki")
    _add_optional_root(search)
    search.add_argument("--query", required=True)
    search.add_argument("-k", type=int, default=5)
    search.set_defaults(func=_cmd_search)

    read = sub.add_parser("read", help="Read one pointer")
    _add_optional_root(read)
    read.add_argument("--pointer", required=True)
    read.set_defaults(func=_cmd_read)

    note = sub.add_parser("note", help="Write a memory note")
    _add_optional_root(note)
    note.add_argument("--title", required=True)
    note.add_argument("--claim", required=True)
    note.add_argument("--kind", default="fact")
    note.add_argument("--status", default="hypothesis")
    note.add_argument("--tag", action="append", default=[])
    note.add_argument("--source", action="append", default=[])
    note.add_argument("--session-id", default="cli")
    note.add_argument("--no-commit", action="store_true")
    note.set_defaults(func=_cmd_note)

    log = sub.add_parser("log", help="Append one transcript event")
    _add_optional_root(log)
    log.add_argument("--text", required=True)
    log.add_argument("--actor", default="user")
    log.add_argument("--session-id", default="cli")
    log.set_defaults(func=_cmd_log)

    injected = sub.add_parser("injected", help="Print the budgeted MEMORY.md")
    _add_optional_root(injected)
    injected.set_defaults(func=_cmd_injected)

    mcp = sub.add_parser("mcp", help="Serve the memory tools over stdio MCP")
    _add_optional_root(mcp)
    mcp.set_defaults(func=_cmd_mcp)

    inst = sub.add_parser("install", help="Register this memory server with a harness")
    inst.add_argument("harness", choices=["opencode", "agy", "claude", "codex", "pi", "dsh", "any", "all"])
    inst.add_argument("--dry-run", action="store_true")
    inst.add_argument("--root", default="")
    inst.add_argument("--home", default="")
    inst.add_argument("--no-skill", action="store_true")
    inst.set_defaults(func=_cmd_install)

    d = sub.add_parser("dream", help="Run offline dreaming pipeline")
    d.add_argument("--root", required=True)
    d.add_argument("--goal", action="append", default=[])
    d.add_argument("--no-d4", action="store_true")
    d.add_argument("--d4-apply", action="store_true")
    d.add_argument("--d4-rebuild", action="store_true")
    d.add_argument("--prune", action="store_true")
    d.set_defaults(func=_cmd_dream)

    r = sub.add_parser("rollback", help="Restore from snapshot")
    r.add_argument("--root", required=True)
    r.add_argument("--snapshot")
    r.add_argument("--list", action="store_true")
    r.set_defaults(func=_cmd_rollback)

    pr = sub.add_parser("prune", help="Archive/delete stale wiki pages")
    pr.add_argument("--root", required=True)
    pr.add_argument("--delete", action="store_true")
    pr.set_defaults(func=_cmd_prune)

    s = sub.add_parser("schedule", help="Idle / scheduled / event trigger")
    s.add_argument("mode", choices=["idle", "scheduled", "event"])
    s.add_argument("--root", required=True)
    s.add_argument("--idle-seconds", type=float, default=300.0)
    s.add_argument("--touch", action="store_true", help="Record activity then check idle")
    s.add_argument("--event-kind", default="manual")
    s.add_argument("--goal", action="append", default=[])
    s.set_defaults(func=_cmd_schedule)

    g = sub.add_parser("d4", help="Goal-evolve from eval failures")
    g.add_argument("--root", required=True)
    g.add_argument("--apply", action="store_true")
    g.add_argument("--rebuild", action="store_true")
    g.add_argument("--failure-json", help="Append one failure JSON object first")
    g.set_defaults(func=_cmd_d4)

    ix = sub.add_parser("index", help="Rebuild local TF-IDF vector index")
    ix.add_argument("--root", required=True)
    ix.add_argument("--query", default="")
    ix.add_argument("-k", type=int, default=5)
    ix.set_defaults(func=_cmd_index)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
