"""Stdio MCP server for the shared Dream memory operations.

Speaks JSON-RPC 2.0 with Content-Length framing, the stdio transport used by
Claude Code, OpenCode, Codex, Pi, and Antigravity (`agy`). stdout is reserved
for protocol messages. Diagnostics go to stderr.

  python -m dream_memory.mcp_server
  python -m dream_memory.mcp_server --root ~/.dream-memory
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from . import __version__
from .ops import run_op

PROTOCOL_FALLBACK = "2025-03-26"
SERVER_INSTRUCTIONS = (
    "dream-memory is a local four-layer memory store (transcripts, notes, wiki, MEMORY.md) "
    "with an offline Dreaming pass. It is a reproduction, not Claude Code. "
    "Call memory_injected if MEMORY.md is not already in the prompt. "
    "Call memory_search before answering from prior sessions, memory_read to open a pointer, "
    "memory_write_note to save a durable fact, memory_log to record a turn, "
    "memory_dream to consolidate, and memory_rollback to list or restore a snapshot."
)

TOOLS: list[dict[str, Any]] = [
    {
        "name": "memory_search",
        "description": "Search long-term memory (past transcripts, memory notes, wiki pages) for a query. Returns matching entries with pointers.",
        "op": "search",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search text"},
                "k": {"type": "number", "description": "Max hits per layer (default 5)"},
                "session_id": {"type": "string"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "memory_read",
        "description": "Read one memory entry by pointer, e.g. notes:note_xxx, wiki:pages/slug, transcript:<session>#<event>.",
        "op": "read",
        "inputSchema": {
            "type": "object",
            "properties": {
                "pointer": {"type": "string", "description": "Pointer returned by memory_search"},
            },
            "required": ["pointer"],
        },
    },
    {
        "name": "memory_write_note",
        "description": "Write a long-term memory note (a fact, rule, plan, warning or preference worth remembering). Cite source pointers when available.",
        "op": "note_write",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "claim": {"type": "string", "description": "The statement to remember"},
                "kind": {"type": "string", "description": "fact | rule | plan | warning | preference (default fact)"},
                "status": {"type": "string", "description": "hypothesis | tested | verified (default hypothesis)"},
                "sources": {"type": "array", "items": {"type": "string"}, "description": "Source pointers"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "session_id": {"type": "string"},
            },
            "required": ["title", "claim"],
        },
    },
    {
        "name": "memory_dream",
        "description": "Run the offline Dreaming pass now: correct notes, update the wiki, promote into MEMORY.md. Returns the run report.",
        "op": "dream",
        "inputSchema": {
            "type": "object",
            "properties": {
                "goals": {"type": "array", "items": {"type": "string"}, "description": "Optional goals for goal-oriented evolution"},
            },
        },
    },
    {
        "name": "memory_rollback",
        "description": "List Dreaming snapshots, or restore memory from a snapshot id.",
        "op": "rollback",
        "inputSchema": {
            "type": "object",
            "properties": {
                "snapshot": {"type": "string", "description": "Snapshot id to restore; omit to list"},
            },
        },
    },
    {
        "name": "memory_injected",
        "description": "Read the budgeted MEMORY.md text (about 200 lines or 25 KB) that a harness would inject at session start.",
        "op": "injected",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "memory_log",
        "description": "Append one transcript event to long-term memory. Use this when the harness does not record the session itself.",
        "op": "log",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Text to record"},
                "actor": {"type": "string", "description": "user | agent | tool | system (default user)"},
                "session_id": {"type": "string"},
            },
            "required": ["text"],
        },
    },
]

_TOOLS_BY_NAME = {tool["name"]: tool for tool in TOOLS}


def _log(message: str) -> None:
    if os.environ.get("DREAM_MEMORY_DEBUG"):
        print(f"[dream-memory-mcp] {message}", file=sys.stderr, flush=True)


_framing = "content-length"


def read_message() -> dict | None:
    """Read one JSON-RPC message.

    Claude Code, Codex, and the unit tests use Content-Length headers.
    Pi 1.10 speaks newline-delimited JSON. The first bytes pick the framing,
    and the reply uses that same framing.
    """
    global _framing
    while True:
        line = sys.stdin.buffer.readline()
        if line == b"":
            return None
        if not line.strip():
            continue
        if line.lstrip().startswith(b"{"):
            _framing = "ndjson"
            return json.loads(line.decode("utf-8"))
        headers: dict[bytes, bytes] = {}
        current = line
        while True:
            if current in (b"\r\n", b"\n"):
                break
            if b":" in current:
                key, value = current.split(b":", 1)
                headers[key.strip().lower()] = value.strip()
            current = sys.stdin.buffer.readline()
            if current == b"":
                return None
        length = int(headers.get(b"content-length", b"0") or b"0")
        if length <= 0:
            continue
        body = sys.stdin.buffer.read(length)
        if len(body) < length:
            return None
        _framing = "content-length"
        return json.loads(body.decode("utf-8"))


def write_message(payload: dict) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if _framing == "ndjson":
        sys.stdout.buffer.write(body + b"\n")
    else:
        sys.stdout.buffer.write(f"Content-Length: {len(body)}\r\n\r\n".encode("ascii"))
        sys.stdout.buffer.write(body)
    sys.stdout.buffer.flush()


def _result(msg_id: Any, result: Any) -> None:
    write_message({"jsonrpc": "2.0", "id": msg_id, "result": result})


def _error(msg_id: Any, code: int, message: str) -> None:
    write_message({"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}})


def _tool_result(text: str, is_error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _public_tools() -> list[dict]:
    return [
        {"name": tool["name"], "description": tool["description"], "inputSchema": tool["inputSchema"]}
        for tool in TOOLS
    ]


def handle(message: dict) -> None:
    method = message.get("method", "")
    msg_id = message.get("id")
    params = message.get("params") or {}
    is_notification = "id" not in message
    if is_notification:
        _log(f"notification {method}")
        return
    if method == "initialize":
        requested = str(params.get("protocolVersion") or PROTOCOL_FALLBACK)
        version = requested if requested.startswith("20") else PROTOCOL_FALLBACK
        _result(msg_id, {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "dream-memory", "version": __version__},
            "instructions": SERVER_INSTRUCTIONS,
        })
        return
    if method == "ping":
        _result(msg_id, {})
        return
    if method == "tools/list":
        _result(msg_id, {"tools": _public_tools()})
        return
    if method == "tools/call":
        name = str(params.get("name") or "")
        tool = _TOOLS_BY_NAME.get(name)
        if tool is None:
            _error(msg_id, -32602, f"unknown tool: {name}")
            return
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            _error(msg_id, -32602, "arguments must be an object")
            return
        try:
            if name == "memory_log":
                arguments = {
                    "actor": arguments.get("actor") or "user",
                    "type": "message",
                    "session_id": arguments.get("session_id"),
                    "content": {"text": str(arguments.get("text") or "")},
                }
            elif name == "memory_rollback":
                snapshot = arguments.get("snapshot")
                arguments = {"snapshot": snapshot} if snapshot else {"list": True}
            result = run_op(tool["op"], arguments)
            text = json.dumps(result, ensure_ascii=False, default=str)
            _result(msg_id, _tool_result(text, False))
        except Exception as exc:
            _result(msg_id, _tool_result(f"{type(exc).__name__}: {exc}", True))
        return
    if method == "resources/list":
        _result(msg_id, {"resources": []})
        return
    if method == "resources/templates/list":
        _result(msg_id, {"resourceTemplates": []})
        return
    if method == "prompts/list":
        _result(msg_id, {"prompts": []})
        return
    if method == "logging/setLevel":
        _result(msg_id, {})
        return
    _error(msg_id, -32601, f"method not found: {method}")


def serve() -> int:
    while True:
        try:
            message = read_message()
        except json.JSONDecodeError as exc:
            write_message({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}})
            continue
        if message is None:
            return 0
        if not isinstance(message, dict):
            write_message({
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "invalid request"},
            })
            continue
        try:
            handle(message)
        except Exception as exc:
            msg_id = message.get("id")
            _log(f"handler error: {exc}")
            if "id" in message:
                _error(msg_id, -32603, f"{type(exc).__name__}: {exc}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dream-memory-mcp", description="Dream memory MCP server (stdio)")
    parser.add_argument("--root", default="", help="Memory directory. Defaults to $DREAM_MEMORY_ROOT or ~/.dream-memory")
    args = parser.parse_args(argv)
    if args.root:
        os.environ["DREAM_MEMORY_ROOT"] = args.root
    return serve()


if __name__ == "__main__":
    raise SystemExit(main())
