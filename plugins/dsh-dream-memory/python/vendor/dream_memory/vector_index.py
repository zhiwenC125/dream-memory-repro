"""Local bag-of-words TF–IDF vector index (stdlib only).

This is NOT a neural embedding index. It provides a reproducible local
similarity search over notes/wiki text without external models or services.
Boundary: no dense embeddings, no ANN libraries; cosine over sparse TF–IDF.
"""

from __future__ import annotations

import json
import math
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .paths import MemoryRoot

_TOKEN = re.compile(r"[a-z0-9]{2,}", re.I)


def tokenize(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN.findall(text or "")]


@dataclass
class VectorHit:
    doc_id: str
    score: float
    snippet: str = ""


@dataclass
class VectorIndex:
    """In-memory TF–IDF index with optional JSON persistence under meta/."""

    root: MemoryRoot | None = None
    docs: dict[str, str] = field(default_factory=dict)
    df: Counter = field(default_factory=Counter)
    tf: dict[str, Counter] = field(default_factory=dict)
    N: int = 0

    @property
    def path(self) -> Path | None:
        if not self.root:
            return None
        return self.root.meta / "vector_index.json"

    def clear(self) -> None:
        self.docs.clear()
        self.df.clear()
        self.tf.clear()
        self.N = 0

    def add(self, doc_id: str, text: str) -> None:
        if doc_id in self.docs:
            self.remove(doc_id)
        tokens = tokenize(text)
        self.docs[doc_id] = text
        counts = Counter(tokens)
        self.tf[doc_id] = counts
        for term in counts:
            self.df[term] += 1
        self.N = len(self.docs)

    def remove(self, doc_id: str) -> None:
        if doc_id not in self.docs:
            return
        counts = self.tf.pop(doc_id)
        for term in counts:
            self.df[term] -= 1
            if self.df[term] <= 0:
                del self.df[term]
        del self.docs[doc_id]
        self.N = len(self.docs)

    def _tfidf_vec(self, counts: Counter) -> dict[str, float]:
        vec: dict[str, float] = {}
        if self.N <= 0:
            return vec
        length = sum(counts.values()) or 1
        for term, c in counts.items():
            df = self.df.get(term) or 0
            if df <= 0:
                continue
            idf = math.log((1 + self.N) / (1 + df)) + 1.0
            vec[term] = (c / length) * idf
        return vec

    @staticmethod
    def _cosine(a: dict[str, float], b: dict[str, float]) -> float:
        if not a or not b:
            return 0.0
        keys = set(a) & set(b)
        dot = sum(a[k] * b[k] for k in keys)
        na = math.sqrt(sum(v * v for v in a.values()))
        nb = math.sqrt(sum(v * v for v in b.values()))
        if na == 0 or nb == 0:
            return 0.0
        return dot / (na * nb)

    def search(self, query: str, k: int = 8) -> list[VectorHit]:
        qvec = self._tfidf_vec(Counter(tokenize(query)))
        hits: list[VectorHit] = []
        for doc_id, counts in self.tf.items():
            score = self._cosine(qvec, self._tfidf_vec(counts))
            if score <= 0:
                continue
            snippet = (self.docs.get(doc_id) or "")[:160].replace("\n", " ")
            hits.append(VectorHit(doc_id=doc_id, score=score, snippet=snippet))
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:k]

    def save(self) -> Path | None:
        path = self.path
        if not path:
            return None
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "kind": "tfidf_bow",
            "docs": self.docs,
            "note": "stdlib TF-IDF; not neural embeddings",
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return path

    def load(self) -> bool:
        path = self.path
        if not path or not path.exists():
            return False
        data = json.loads(path.read_text(encoding="utf-8"))
        self.clear()
        for doc_id, text in (data.get("docs") or {}).items():
            self.add(doc_id, text)
        return True

    def rebuild_from_memory_root(self, root: MemoryRoot | None = None) -> int:
        """Index wiki pages and note claim texts under a memory-root."""
        mr = root or self.root
        if mr is None:
            raise ValueError("memory root required")
        self.root = mr
        self.clear()
        wiki_dir = mr.wiki_pages
        if wiki_dir.exists():
            for p in wiki_dir.glob("*.md"):
                self.add(f"wiki:{p.stem}", p.read_text(encoding="utf-8"))
        notes_root = mr.notes_by_date
        if notes_root.exists():
            for p in notes_root.rglob("note_*.md"):
                self.add(f"note:{p.stem}", p.read_text(encoding="utf-8"))
        self.save()
        return self.N
