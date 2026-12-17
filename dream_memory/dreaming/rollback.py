"""Rollback memory-root layers from a dreaming snapshot.

Saves pre-rollback state so the rollback itself can be undone.
"""

from __future__ import annotations

import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..paths import MemoryRoot


@dataclass
class RollbackResult:
    snapshot_id: str
    restored: list[str] = field(default_factory=list)
    pre_rollback_snapshot: str = ""
    audit_path: str = ""
    ok: bool = True
    reason: str = ""


def list_snapshots(root: MemoryRoot | str) -> list[str]:
    mr = root if isinstance(root, MemoryRoot) else MemoryRoot(root)
    if not mr.dream_snapshots.exists():
        return []
    return sorted(p.name for p in mr.dream_snapshots.iterdir() if p.is_dir())


def _copy_layers(src_root: Path, dest: Path, layers: list[str]) -> list[str]:
    restored = []
    for name in layers:
        src = src_root / name
        if not src.exists():
            continue
        target = dest / name
        if src.is_dir():
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(src, target)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)
        restored.append(name)
    return restored


def rollback_from_snapshot(
    root: MemoryRoot | str,
    snapshot_id: str,
    *,
    layers: list[str] | None = None,
) -> RollbackResult:
    """Restore MEMORY.md / notes / wiki / meta from dreaming/snapshots/{id}.

    Does not restore transcripts. Before restoring, saves current state under
    dreaming/snapshots/pre_rollback_{snapshot_id}_{ts}/ and records that path
    in the audit so the rollback can be undone.
    """
    mr = root if isinstance(root, MemoryRoot) else MemoryRoot(root)
    mr.ensure_layout()
    snap = mr.dream_snapshots / snapshot_id
    result = RollbackResult(snapshot_id=snapshot_id)
    if not snap.is_dir():
        result.ok = False
        result.reason = f"snapshot not found: {snapshot_id}"
        return result

    layers = layers or ["MEMORY.md", "notes", "wiki", "meta"]

    # Save current state for undo
    ts = time.strftime("%Y%m%dT%H%M%S")
    pre_id = f"pre_rollback_{snapshot_id}_{ts}"
    pre_dir = mr.dream_snapshots / pre_id
    pre_dir.mkdir(parents=True, exist_ok=True)
    _copy_layers(mr.root, pre_dir, layers)
    result.pre_rollback_snapshot = pre_id

    # Remove current layer files/dirs that will be replaced, then restore
    for name in layers:
        dest = mr.root / name
        src = snap / name
        if dest.exists() and not src.exists():
            # File created after snapshot — remove so rollback clears it
            if dest.is_dir():
                shutil.rmtree(dest)
            else:
                dest.unlink()
        elif dest.exists() and src.exists():
            if dest.is_dir():
                shutil.rmtree(dest)
            else:
                dest.unlink()

    result.restored = _copy_layers(snap, mr.root, layers)

    audit = {
        "event": "rollback",
        "snapshot_id": snapshot_id,
        "restored": result.restored,
        "pre_rollback_snapshot": pre_id,
        "pre_rollback_path": str(pre_dir),
        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "note": "To undo this rollback, restore from pre_rollback_snapshot",
    }
    path = mr.dream_audits / f"rollback_{snapshot_id}_{int(time.time())}.json"
    path.write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    result.audit_path = str(path)
    result.reason = "restored"
    return result
