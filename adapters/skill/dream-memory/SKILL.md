---
name: dream-memory
description: Search, read, and write long-term Dream memory (notes, wiki, MEMORY.md) and run offline dreaming. Use when the user asks what was remembered, to save a durable fact, or to consolidate memory between sessions.
---

<!-- dream-memory-managed -->

## When to use

This is a local four-layer memory store. It reproduces the Dream memory design. It is not Claude Code source, and the default judgment is an offline rule stand-in.

- At the start of a session, the budgeted MEMORY.md may already be in context. If it is not, call `memory_injected`.
- Call `memory_search` before answering questions about prior decisions, people, or project facts.
- Call `memory_read` on a pointer from search when you need the full note, wiki page, or transcript event.
- Call `memory_write_note` for a fact, rule, plan, warning, or preference that should survive this session. Prefer status `hypothesis` unless you verified it. Cite source pointers when you have them.
- Call `memory_log` to record an important user or assistant turn when the harness does not record transcripts itself.
- Call `memory_dream` to consolidate notes into the wiki and MEMORY.md.
- Call `memory_rollback` with no snapshot to list snapshots, or with a snapshot id to restore.

Do not claim a note was saved unless the tool returned a note id.
