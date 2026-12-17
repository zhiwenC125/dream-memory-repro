"""Dreaming triggers: idle, scheduled, event — atomic single-flight per memory-root.

Records job status under dreaming/queue/{pending,running,done,failed}/.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..paths import MemoryRoot
from .governance import LockError, acquire_exclusive_lock_file
from .pipeline import DreamReport, run_dreaming


class DreamingBusyError(RuntimeError):
    pass


@dataclass
class ScheduleResult:
    triggered: bool
    reason: str
    run_id: str = ""
    job_id: str = ""
    report: dict = field(default_factory=dict)
    skipped: bool = False


@dataclass
class DreamScheduler:
    root: MemoryRoot
    idle_seconds: float = 300.0
    run_fn: Callable[..., DreamReport] = run_dreaming
    lease_seconds: float = 3600.0

    def __post_init__(self) -> None:
        self.root.ensure_layout()
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        for name in ("pending", "running", "done", "failed"):
            (self.root.dream_queue / name).mkdir(parents=True, exist_ok=True)

    @property
    def lock_path(self) -> Path:
        return self.root.dreaming / "locks" / "dreaming.lock"

    @property
    def state_path(self) -> Path:
        return self.root.dreaming / "scheduler_state.json"

    def _load_state(self) -> dict[str, Any]:
        if not self.state_path.exists():
            return {"last_activity_at": 0.0, "last_dream_at": 0.0, "events": []}
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def _save_state(self, state: dict[str, Any]) -> None:
        self.state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")

    def touch_activity(self) -> None:
        state = self._load_state()
        state["last_activity_at"] = time.time()
        self._save_state(state)

    def push_event(self, kind: str, payload: dict | None = None) -> None:
        state = self._load_state()
        events = list(state.get("events") or [])
        events.append({"kind": kind, "payload": payload or {}, "at": time.time()})
        state["events"] = events[-100:]
        self._save_state(state)

    def _job_path(self, stage: str, job_id: str) -> Path:
        return self.root.dream_queue / stage / f"{job_id}.json"

    def _write_job(self, stage: str, job_id: str, payload: dict) -> Path:
        path = self._job_path(stage, job_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = dict(payload)
        payload["stage"] = stage
        payload["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return path

    def _move_job(self, job_id: str, src: str, dst: str, payload: dict) -> None:
        old = self._job_path(src, job_id)
        if old.exists():
            old.unlink()
        self._write_job(dst, job_id, payload)

    def _acquire_global(self) -> str:
        token = uuid.uuid4().hex
        try:
            acquire_exclusive_lock_file(
                self.lock_path,
                {"token": token, "owner": "dream:scheduler"},
                lease_seconds=self.lease_seconds,
                agent_id="dream:scheduler",
            )
        except LockError as exc:
            raise DreamingBusyError("dreaming already running for this memory-root") from exc
        return token

    def _release_global(self, token: str) -> None:
        if not self.lock_path.exists():
            return
        try:
            cur = json.loads(self.lock_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return
        if cur.get("token") == token:
            try:
                self.lock_path.unlink()
            except OSError:
                pass

    def _run_exclusive(self, *, goals: list[str] | None = None, reason: str) -> ScheduleResult:
        job_id = f"job_{time.strftime('%Y%m%dT%H%M%S')}_{uuid.uuid4().hex[:6]}"
        job = {"id": job_id, "trigger": reason, "goals": goals or []}
        self._write_job("pending", job_id, job)
        try:
            token = self._acquire_global()
        except DreamingBusyError as exc:
            job["error"] = str(exc)
            self._move_job(job_id, "pending", "failed", job)
            return ScheduleResult(triggered=False, reason=str(exc), skipped=True, job_id=job_id)
        self._move_job(job_id, "pending", "running", job)
        try:
            # Nested run_dreaming should not take a second lock
            report = self.run_fn(self.root, goals=goals, acquire_lock=False)
            state = self._load_state()
            state["last_dream_at"] = time.time()
            state["last_trigger"] = reason
            self._save_state(state)
            job["run_id"] = report.run_id
            job["audit_path"] = report.audit_path
            self._move_job(job_id, "running", "done", job)
            return ScheduleResult(
                triggered=True,
                reason=reason,
                run_id=report.run_id,
                job_id=job_id,
                report={"audit_path": report.audit_path, "correct": report.correct},
            )
        except Exception as exc:
            job["error"] = f"{type(exc).__name__}: {exc}"
            self._move_job(job_id, "running", "failed", job)
            raise
        finally:
            self._release_global(token)

    def trigger_idle(self, *, now: float | None = None, goals: list[str] | None = None) -> ScheduleResult:
        now = now if now is not None else time.time()
        state = self._load_state()
        last_act = float(state.get("last_activity_at") or 0)
        if last_act and (now - last_act) < self.idle_seconds:
            return ScheduleResult(
                triggered=False,
                reason=f"not idle yet ({now - last_act:.1f}s < {self.idle_seconds}s)",
                skipped=True,
            )
        return self._run_exclusive(goals=goals, reason="idle")

    def trigger_scheduled(self, *, goals: list[str] | None = None) -> ScheduleResult:
        return self._run_exclusive(goals=goals, reason="scheduled")

    def trigger_event(self, kind: str, payload: dict | None = None, *, goals: list[str] | None = None) -> ScheduleResult:
        self.push_event(kind, payload)
        return self._run_exclusive(goals=goals, reason=f"event:{kind}")
