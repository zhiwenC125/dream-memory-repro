# Dream memory reproduction — implementation note

For Blorky (mechanism check) and Greeny (Chinese README).

Source anchors (do not invent beyond these):

- `/workspace/claude-memory/source-article.md` — Anthropic Engineering, *The components of agent memory* (Lance Martin, 2026-11-06)
- `/workspace/claude-memory/article-breakdown.md`
- `/workspace/claude-memory/02-amberlie-architecture-repro.md`
- `/workspace/claude-memory/Claude-Agent-Memory-拆解与架构复现方案.md`

## What this is

A **minimal, runnable, offline** reproduction of the article's four-layer memory hierarchy plus offline Dreaming. Python 3 stdlib only (plus SQLite FTS5). **No API keys, no network model calls.**

Model-shaped steps (note correction judgment, wiki draft grouping, alias repair) use `dream_memory/dreaming/standin.py` — a deterministic heuristic stand-in. Swap later for a real LLM adapter without changing the pipeline order.

## Four layers → code

| Layer | Article role | Code | On disk under `memory-root/` |
|---|---|---|---|
| L0 Transcripts | Searchable event log; Dreaming ground truth | `transcripts.py` | `transcripts/sessions/*.jsonl` + `transcripts/index/sessions.sqlite` (FTS5) |
| L1 Memory notes | Salient observations / rules / plans | `notes.py` | `notes/_staging/`, `notes/by-date/...` |
| L2 Wiki | Linked topic pages | `wiki.py` | `wiki/pages/*.md`, `wiki/index.md`, `wiki/_graph/*.json` |
| L3 Injected context | Tiny per-session preload | `injected.py` + `budget.py` | `MEMORY.md` |

Online session surface: `session.py` (inject → log → note_draft/commit → search).

Layout mirrors architecture repro §2.2 (simplified; no locks/entity-ownership yet).

## Budget (Claude Code reference)

Article / Claude Code auto memory: load **first 200 lines or 25 KB**.

- Enforced in `budget.py` (`MAX_LINES=200`, `MAX_BYTES=25600`).
- Session load uses `trim_to_budget`.
- Dreaming writes use `assert_within_budget` (fail closed).
- Overflow policy for promotion: keep standing-rule lines that fit; demote the rest to `# Memory Index` pointers (`injected.rebuild_from_notes`).

## Note status machine

`hypothesis → tested → verified` (+ `deprecated` / `conflict`).

- `verified` requires ≥1 source pointer (`transcript:...#...` or other).
- Only `verified` notes with sources are candidates for L3 standing rules.

## Dreaming tasks

Orchestrator: `dreaming/pipeline.py` — phase order from architecture repro §4.4:

1. Snapshot `MEMORY.md` / notes / wiki / meta
2. **D1 Correct** (`correct.py`) — judge notes vs transcript ground truth via stand-in
3. **D5 Gap fill** (pre, no stubs)
4. **D2 Wiki upsert** (`wiki_upsert.py`) — group notes by tag into pages
5. **D5 Gap fill** (post, stubs allowed) — alias repoint (e.g. `escrow-agreement` → `buyer-form-escrow-agreement`) then stubs
6. **D3 Promote** (`promote.py`) — rebuild `MEMORY.md` under budget
7. Audit JSON + markdown under `dreaming/audits/`

**Not covered in this MVP:**

- **D4 goal-evolve** (LAB-style instruction evolution; needs eval-failure feedback loop) — implemented (goal_evolve + instructions; D2 reads policy). Offline stand-in. See FULL-REPRO.md.
- **Multi-agent concurrent write governance** (single entity / single page, single-writer or merger queue, verbatim retention, locks) — **not implemented.** Wiki `owners` / `write_mode` fields exist but are not enforced.
- Real LLM salience / wiki quality / general NLI (stand-in only detects shared-entity directional conflicts)
- Embedding index; idle/cron Dreaming scheduler; GitHub push
- **Stand-in correction is demo-scoped:** it mainly recognizes directional conflicts (east/west and similar) in the Pokémon / Mt. Moon demo scene. A similar east/west contradiction outside that domain may not be corrected.
- **Duplicate-page merge only covers confirmed aliases** (the small alias table). It does not detect arbitrary duplicate pages.
- **Wiki prune** — prune.py archives stale pages / drops deprecated claims with audit.
- This project is a **minimal runnable reproduction**, not a complete reproduction of Claude Dreaming.

**Blorky review fixes (2026-12-17):**

1. Correction reads ordinary transcript `text` (not only fixture keys); notes without sources search transcripts.
2. Wiki upsert is incremental (preserves manual body; merges claims region); duplicate merge via confirmed aliases; optional source-check flags.
3. Promote builds under budget without wiping Standing Rules; overflow keeps a usable index or a `(more) … → search notes layer` summary.
4. Gap-fill repoints only confirmed aliases (no slug-containment); does not create unsourced stub pages.

## How to run

From `/workspace/dream-memory`:

```bash
python3 demo/run_demo.py
python3 -m unittest discover -s tests -v
```

Demo loop: Session A writes a *wrong* Mt. Moon direction note + a verified plan → Dreaming corrects and promotes → Session B reads injected `MEMORY.md` and can search.

## Pointer format

- `transcript:{session_id}#{event_id}`
- `notes:{note_id}`
- `wiki:pages/{slug}`

## Deviations from materials (intentional)

1. **Stand-in instead of Claude** for correction / wiki drafting — required for keyless local demo.
2. **No D4** — architecture marks it medium–low feasibility / long-horizon feedback.
3. **Simplified directory** — no `locks/`, `entity-ownership.json` writer enforcement, or embedding store.
4. **Wiki merge** — D2 merges into a managed claims region; not a full LLM merge/prune pass.
5. **Demo narrative** uses Mt. Moon / PokéCenter and escrow alias names from the article as fixtures; it does not claim to reproduce Pokémon / LAB benchmark scores.
