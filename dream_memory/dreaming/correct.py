"""D1: Correct notes against transcripts (transcript = ground truth).

Uses ordinary transcript text, not only fixture annotation fields.
Notes without source pointers still get checked by searching transcripts.
Judgment goes through a pluggable adapter (default: offline rules, not Claude).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..notes import Note, NoteStore
from ..transcripts import Event, TranscriptStore
from .adapters import JudgeAdapter, get_default_judge
from .standin import event_texts


@dataclass
class CorrectResult:
    checked: int = 0
    corrected: int = 0
    patches: list[dict] = field(default_factory=list)
    judge: str = "offline"


def _query_tokens(claim: str) -> list[str]:
    stop = {
        "the", "a", "an", "of", "is", "on", "to", "and", "by", "via", "for", "in",
        "east", "west", "north", "south", "left", "right", "side",
    }
    toks = re.findall(r"[A-Za-z0-9]+", claim.lower())
    return [t for t in toks if t not in stop and len(t) > 2][:8]


def _gather_events(
    note: Note,
    transcripts: TranscriptStore,
    *,
    session_cache: dict[str, list[Event]],
) -> list[Event]:
    """Resolve note sources; if empty, search transcripts for related text."""
    events: list[Event] = []
    seen: set[str] = set()

    def add(ev: Event | None) -> None:
        if ev is None or ev.event_id in seen:
            return
        seen.add(ev.event_id)
        events.append(ev)

    def session_events(sid: str) -> list[Event]:
        if sid not in session_cache:
            session_cache[sid] = transcripts.load_session(sid)
        return session_cache[sid]

    for src in note.sources:
        if src.startswith("transcript:"):
            rest = src[len("transcript"):].lstrip(":")
            if "#" in rest:
                sid, eid = rest.split("#", 1)
                for e in session_events(sid):
                    if e.event_id == eid:
                        add(e)
                        break
                else:
                    add(transcripts.resolve_pointer(src))
            else:
                add(transcripts.resolve_pointer(src))

    if events:
        return events

    tokens = _query_tokens(note.claim)
    if tokens:
        fts_q = " OR ".join(tokens)
        for hit in transcripts.search(fts_q, k=20):
            sid, eid = hit["session_id"], hit["event_id"]
            for e in session_events(sid):
                if e.event_id == eid:
                    add(e)
                    break

    # Fallback scan: any shared content token in ordinary transcript text.
    # No domain-specific place vocabulary.
    if not events and tokens:
        for path in sorted(transcripts.root.transcripts.glob("*.jsonl")):
            for e in session_events(path.stem):
                blob = " ".join(event_texts(e)).lower()
                if any(t in blob for t in tokens):
                    add(e)
                    if len(events) >= 20:
                        return events
    return events


def run_correct(
    notes: NoteStore,
    transcripts: TranscriptStore,
    *,
    judge: JudgeAdapter | None = None,
) -> CorrectResult:
    adapter = judge or get_default_judge()
    result = CorrectResult(judge=type(adapter).__name__)
    session_cache: dict[str, list[Event]] = {}

    for note in notes.list_committed():
        result.checked += 1
        events = _gather_events(note, transcripts, session_cache=session_cache)
        if not events:
            continue

        verdict = adapter.judge_note(note, events)
        if not verdict.contradicted or not verdict.correction:
            continue

        old_claim = note.claim
        note.claim = verdict.correction
        note.status = "verified" if verdict.confident else "tested"
        note.confidence = 0.9 if verdict.confident else 0.6
        if not note.sources:
            note.sources = [events[0].pointer()]
        note.evidence = (
            (note.evidence + "\n" if note.evidence else "")
            + f"- Dreaming correction: {verdict.reason}\n"
        )
        notes.save(note)
        result.corrected += 1
        result.patches.append(
            {
                "note_id": note.id,
                "old": old_claim,
                "new": note.claim,
                "reason": verdict.reason,
            }
        )
    return result
