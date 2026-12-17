"""Pluggable judgment adapters for Dreaming correction / reflection.

Default: OfflineRuleJudge — deterministic heuristics, NO network, NO API keys.
Optional: HttpLLMJudge — POST to an OpenAI-compatible endpoint when
DREAM_MEMORY_LLM_URL (and optional DREAM_MEMORY_LLM_KEY) are set.

The offline rules are NOT Claude's judgment; they only exercise the plumbing.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Protocol

from ..notes import Note
from ..transcripts import Event
from .standin import CorrectionVerdict, event_texts, judge_note_against_events
from .failure_reflect import apply_reflection


class JudgeAdapter(Protocol):
    def judge_note(self, note: Note, events: list[Event]) -> CorrectionVerdict: ...

    def reflect_failure(self, failure: dict, current_instructions: str) -> str:
        """Return proposed wiki-build instruction text after an eval failure."""
        ...


# Direction poles and stopwords used by the offline rule judge.
_OPPOSITES = [
    ("east", "west"),
    ("north", "south"),
    ("left", "right"),
    ("above", "below"),
]

_STOP = {
    "the", "a", "an", "of", "is", "on", "to", "and", "by", "via", "for", "in",
    "at", "from", "with", "that", "this", "it", "be", "are", "was", "were",
    "side", "near", "next", "into", "onto",
} | {x for pair in _OPPOSITES for x in pair}


def _norm(s: str) -> str:
    s = s.replace("é", "e").replace("É", "e")
    return re.sub(r"\s+", " ", s).strip().lower()


def _content_tokens(s: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", _norm(s)) if t not in _STOP and len(t) > 1}


def _directional_conflict(a: str, b: str) -> bool:
    for x, y in _OPPOSITES:
        if x in a and y in b and x not in b:
            return True
        if y in a and x in b and y not in b:
            return True
    return False


def content_overlap(a: str, b: str) -> int:
    """Shared content tokens (places, nouns, etc.) — domain-agnostic."""
    return len(_content_tokens(a) & _content_tokens(b))


@dataclass
class OfflineRuleJudge:
    """Heuristic east/west-style contradiction detector.

    Not Claude. Requires shared content tokens + opposing direction poles.
    Works for library/Main Street as well as PokéCenter/Mt. Moon.
    """

    min_overlap: int = 1

    def judge_note(self, note: Note, events: list[Event]) -> CorrectionVerdict:
        # Prefer the shared standin implementation (kept in sync for tests).
        return judge_note_against_events(note, events)

    def reflect_failure(self, failure: dict, current_instructions: str) -> str:
        return apply_reflection(failure, current_instructions)


class HttpLLMJudge:
    """Optional remote judge. Requires DREAM_MEMORY_LLM_URL; never used by default."""

    url: str
    api_key: str | None = None
    model: str = "gpt-4o-mini"
    timeout_s: float = 30.0
    fallback: JudgeAdapter | None = None

    def _post(self, messages: list[dict]) -> str:
        payload = json.dumps(
            {"model": self.model, "messages": messages, "temperature": 0}
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(self.url, data=payload, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"]

    def judge_note(self, note: Note, events: list[Event]) -> CorrectionVerdict:
        try:
            evidence = []
            for e in events:
                evidence.extend(event_texts(e))
            prompt = (
                "Decide if the note claim contradicts the transcript evidence. "
                "Reply JSON: {\"contradicted\": bool, \"correction\": str|null, "
                "\"confident\": bool, \"reason\": str}.\n"
                f"CLAIM: {note.claim}\nEVIDENCE:\n" + "\n".join(evidence[:20])
            )
            raw = self._post([{"role": "user", "content": prompt}])
            # Extract JSON object
            m = re.search(r"\{.*\}", raw, re.DOTALL)
            obj = json.loads(m.group(0) if m else raw)
            return CorrectionVerdict(
                contradicted=bool(obj.get("contradicted")),
                correction=obj.get("correction"),
                confident=bool(obj.get("confident", True)),
                reason=str(obj.get("reason") or "llm"),
            )
        except (urllib.error.URLError, urllib.error.HTTPError, KeyError, json.JSONDecodeError, TimeoutError, OSError) as exc:
            fb = self.fallback or OfflineRuleJudge()
            v = fb.judge_note(note, events)
            v.reason = f"llm_fallback:{exc.__class__.__name__}; {v.reason}"
            return v

    def reflect_failure(self, failure: dict, current_instructions: str) -> str:
        try:
            prompt = (
                "Update wiki construction instructions after this eval failure. "
                "Return the full revised instruction markdown only.\n"
                f"FAILURE: {json.dumps(failure)}\nCURRENT:\n{current_instructions}"
            )
            return self._post([{"role": "user", "content": prompt}])
        except (urllib.error.URLError, urllib.error.HTTPError, KeyError, json.JSONDecodeError, TimeoutError, OSError):
            fb = self.fallback or OfflineRuleJudge()
            return fb.reflect_failure(failure, current_instructions)


def get_default_judge() -> JudgeAdapter:
    """Factory: offline unless DREAM_MEMORY_LLM_URL is set."""
    url = os.environ.get("DREAM_MEMORY_LLM_URL", "").strip()
    if url:
        return HttpLLMJudge(
            url=url,
            api_key=os.environ.get("DREAM_MEMORY_LLM_KEY") or None,
            model=os.environ.get("DREAM_MEMORY_LLM_MODEL", "gpt-4o-mini"),
            fallback=OfflineRuleJudge(),
        )
    return OfflineRuleJudge()
