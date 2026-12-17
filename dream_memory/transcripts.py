"""L0: transcript event log + SQLite FTS5 retrieval index.

Transcript search is the foundation of memory (article). Notes/wiki claims
must be checkable against transcript pointers.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .paths import MemoryRoot


@dataclass
class Event:
    event_id: str
    session_id: str
    ts: str
    actor: str  # user|agent|tool|system
    type: str  # message|tool_call|tool_result|memory_write|score_feedback|state_obs
    content: dict[str, Any]
    salience_tag: str | None = None
    refs: list[str] = field(default_factory=list)
    hash: str = ""

    def pointer(self) -> str:
        return f"transcript:{self.session_id}#{self.event_id}"


def _hash_event(payload: dict[str, Any]) -> str:
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return "sha256:" + hashlib.sha256(blob).hexdigest()


class TranscriptStore:
    def __init__(self, root: MemoryRoot):
        self.root = root
        self.root.ensure_layout()
        self._init_index()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.root.transcript_index)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_index(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS events (
                  event_id TEXT PRIMARY KEY,
                  session_id TEXT NOT NULL,
                  ts TEXT NOT NULL,
                  actor TEXT,
                  type TEXT,
                  content_json TEXT NOT NULL,
                  salience_tag TEXT,
                  pointer TEXT NOT NULL
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS events_fts USING fts5(
                  event_id UNINDEXED,
                  session_id UNINDEXED,
                  body
                );
                """
            )

    def session_path(self, session_id: str) -> Path:
        return self.root.transcripts / f"{session_id}.jsonl"

    def append(
        self,
        session_id: str,
        *,
        actor: str,
        type: str,
        content: dict[str, Any],
        salience_tag: str | None = None,
        refs: list[str] | None = None,
        ts: str | None = None,
        event_id: str | None = None,
    ) -> Event:
        evt = Event(
            event_id=event_id or f"evt_{uuid.uuid4().hex[:12]}",
            session_id=session_id,
            ts=ts or time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            actor=actor,
            type=type,
            content=content,
            salience_tag=salience_tag,
            refs=list(refs or []),
        )
        payload = asdict(evt)
        payload.pop("hash", None)
        evt.hash = _hash_event(payload)
        payload["hash"] = evt.hash

        path = self.session_path(session_id)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")

        body = json.dumps(content, ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO events
                (event_id, session_id, ts, actor, type, content_json, salience_tag, pointer)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    evt.event_id,
                    evt.session_id,
                    evt.ts,
                    evt.actor,
                    evt.type,
                    json.dumps(content, ensure_ascii=False),
                    evt.salience_tag,
                    evt.pointer(),
                ),
            )
            conn.execute("DELETE FROM events_fts WHERE event_id = ?", (evt.event_id,))
            conn.execute(
                "INSERT INTO events_fts(event_id, session_id, body) VALUES (?, ?, ?)",
                (evt.event_id, evt.session_id, body),
            )
        return evt

    def load_session(self, session_id: str) -> list[Event]:
        path = self.session_path(session_id)
        if not path.exists():
            return []
        out: list[Event] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            d = json.loads(line)
            out.append(
                Event(
                    event_id=d["event_id"],
                    session_id=d["session_id"],
                    ts=d["ts"],
                    actor=d["actor"],
                    type=d["type"],
                    content=d["content"],
                    salience_tag=d.get("salience_tag"),
                    refs=d.get("refs") or [],
                    hash=d.get("hash", ""),
                )
            )
        return out

    def get(self, session_id: str, event_id: str) -> Event | None:
        for e in self.load_session(session_id):
            if e.event_id == event_id:
                return e
        return None

    def resolve_pointer(self, pointer: str) -> Event | None:
        # transcript:{session_id}#{event_id}
        if not pointer.startswith("transcript:"):
            return None
        rest = pointer[len("transcript:") :]
        if "#" not in rest:
            return None
        session_id, event_id = rest.split("#", 1)
        return self.get(session_id, event_id)

    def search(self, query: str, k: int = 8) -> list[dict[str, Any]]:
        q = query.strip()
        if not q:
            return []
        with self._connect() as conn:
            try:
                rows = conn.execute(
                    """
                    SELECT e.event_id, e.session_id, e.ts, e.actor, e.type,
                           e.content_json, e.pointer,
                           bm25(events_fts) AS score
                    FROM events_fts
                    JOIN events e ON e.event_id = events_fts.event_id
                    WHERE events_fts MATCH ?
                    ORDER BY bm25(events_fts)
                    LIMIT ?
                    """,
                    (q, k),
                ).fetchall()
            except sqlite3.OperationalError:
                # FTS query syntax issues → fallback LIKE on content_json
                rows = conn.execute(
                    """
                    SELECT event_id, session_id, ts, actor, type, content_json, pointer,
                           0.0 AS score
                    FROM events
                    WHERE content_json LIKE ?
                    ORDER BY ts DESC
                    LIMIT ?
                    """,
                    (f"%{q}%", k),
                ).fetchall()
        hits = []
        for r in rows:
            hits.append(
                {
                    "pointer": r["pointer"],
                    "session_id": r["session_id"],
                    "event_id": r["event_id"],
                    "ts": r["ts"],
                    "actor": r["actor"],
                    "type": r["type"],
                    "content": json.loads(r["content_json"]),
                    "score": r["score"],
                }
            )
        return hits

    def all_events(self) -> list[Event]:
        events: list[Event] = []
        for path in sorted(self.root.transcripts.glob("*.jsonl")):
            events.extend(self.load_session(path.stem))
        return events
