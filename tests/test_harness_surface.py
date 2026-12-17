"""Shared operations, stdio MCP, CLI, and harness adapter files."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dream_memory.cli import main as cli_main  # noqa: E402
from dream_memory.install_harness import install  # noqa: E402
from dream_memory.ops import run_op  # noqa: E402


def _frame(obj: dict) -> bytes:
    body = json.dumps(obj).encode("utf-8")
    return f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body


def _read_frame(stdout) -> dict:
    headers = {}
    while True:
        line = stdout.readline()
        if line == b"":
            raise AssertionError("MCP server closed stdout")
        if line in (b"\r\n", b"\n"):
            break
        key, value = line.split(b":", 1)
        headers[key.strip().lower()] = value.strip()
    length = int(headers[b"content-length"])
    body = stdout.read(length)
    return json.loads(body.decode("utf-8"))


class OpsAndCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_ops_round_trip_and_cli(self):
        logged = run_op("log", {
            "root": self.root,
            "session_id": "ses cli",
            "actor": "user",
            "content": {"text": "Mt. Moon entrance is east of the PokéCenter"},
        })
        self.assertTrue(logged["pointer"].startswith("transcript:ses_cli#"))
        note = run_op("note_write", {
            "root": self.root,
            "title": "方位",
            "claim": "入口在西边",
            "sources": logged["pointer"],
            "tags": "navigation",
        })
        self.assertTrue(note["note_id"].startswith("note_"))
        found = run_op("read", {"root": self.root, "pointer": note["pointer"]})
        self.assertTrue(found["found"])
        self.assertIn("入口在西边", found["markdown"])
        hits = run_op("search", {"root": self.root, "query": "入口"})
        self.assertGreaterEqual(len(hits["notes"]), 1)
        buf = StringIO()
        with redirect_stdout(buf):
            code = cli_main(["search", "--root", self.root, "--query", "入口"])
        self.assertEqual(code, 0)
        self.assertIn("入口在西边", buf.getvalue())
        injected = run_op("injected", {"root": self.root})
        self.assertIn("text", injected)
        dreamed = run_op("dream", {"root": self.root})
        self.assertTrue(dreamed["run_id"].startswith("dream_"))
        listed = run_op("rollback", {"root": self.root, "list": True})
        self.assertGreaterEqual(len(listed["snapshots"]), 1)

    def test_bridge_uses_shared_ops(self):
        bridge = ROOT / "plugins" / "dsh-dream-memory" / "python" / "bridge.py"
        proc = subprocess.run(
            [sys.executable, str(bridge), "ping"],
            input=b"{}\n",
            capture_output=True,
            check=False,
            env={**os.environ, "DREAM_MEMORY_PY_PATH": str(ROOT)},
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode())
        payload = json.loads(proc.stdout.decode())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["result"]["dream_memory_version"], "0.3.0")


class McpServerTests(unittest.TestCase):
    def test_stdio_handshake_and_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.Popen(
                [sys.executable, "-m", "dream_memory.mcp_server", "--root", tmp],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(ROOT),
            )
            try:
                assert proc.stdin and proc.stdout
                proc.stdin.write(_frame({
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}},
                }))
                proc.stdin.write(_frame({"jsonrpc": "2.0", "method": "notifications/initialized"}))
                proc.stdin.write(_frame({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}))
                proc.stdin.flush()
                init = _read_frame(proc.stdout)
                tools = _read_frame(proc.stdout)
                self.assertEqual(init["id"], 1)
                self.assertEqual(init["result"]["protocolVersion"], "2025-03-26")
                self.assertEqual(init["result"]["serverInfo"]["name"], "dream-memory")
                self.assertIn("not Claude Code", init["result"]["instructions"])
                names = sorted(tool["name"] for tool in tools["result"]["tools"])
                self.assertEqual(names, [
                    "memory_dream",
                    "memory_injected",
                    "memory_log",
                    "memory_read",
                    "memory_rollback",
                    "memory_search",
                    "memory_write_note",
                ])
                self.assertNotIn("op", tools["result"]["tools"][0])
                proc.stdin.write(_frame({
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "memory_write_note", "arguments": {"title": "方位", "claim": "入口在东边"}},
                }))
                proc.stdin.write(_frame({
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "memory_search", "arguments": {"query": "入口"}},
                }))
                proc.stdin.write(_frame({"jsonrpc": "2.0", "id": 5, "method": "unknown/method"}))
                proc.stdin.flush()
                wrote = _read_frame(proc.stdout)
                searched = _read_frame(proc.stdout)
                unknown = _read_frame(proc.stdout)
                self.assertFalse(wrote["result"]["isError"])
                body = json.loads(wrote["result"]["content"][0]["text"])
                self.assertTrue(body["note_id"].startswith("note_"))
                hits = json.loads(searched["result"]["content"][0]["text"])
                self.assertGreaterEqual(len(hits["notes"]), 1)
                self.assertEqual(unknown["error"]["code"], -32601)
                proc.stdin.close()
                code = proc.wait(timeout=10)
                err = proc.stderr.read().decode() if proc.stderr else ""
                self.assertEqual(code, 0, err)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()

    def test_newline_delimited_framing(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.Popen(
                [sys.executable, "-m", "dream_memory.mcp_server", "--root", tmp],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(ROOT),
            )
            try:
                assert proc.stdin and proc.stdout
                proc.stdin.write(b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{}}}\n')
                proc.stdin.write(b'{"jsonrpc":"2.0","id":2,"method":"tools/list"}\n')
                proc.stdin.flush()
                first = json.loads(proc.stdout.readline().decode())
                second = json.loads(proc.stdout.readline().decode())
                self.assertEqual(first["id"], 1)
                self.assertEqual(first["result"]["serverInfo"]["name"], "dream-memory")
                self.assertEqual(second["id"], 2)
                self.assertGreaterEqual(len(second["result"]["tools"]), 5)
                proc.stdin.close()
                self.assertEqual(proc.wait(timeout=10), 0)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()


class HookTests(unittest.TestCase):
    def test_claude_and_agy_payloads(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "DREAM_MEMORY_ROOT": tmp}
            claude = subprocess.run(
                [sys.executable, "-m", "dream_memory.hooks", "--format", "claude"],
                input=b"{}\n",
                capture_output=True,
                check=False,
                env=env,
                cwd=str(ROOT),
            )
            self.assertEqual(claude.returncode, 0, claude.stderr.decode())
            payload = json.loads(claude.stdout.decode())
            self.assertIn("MEMORY.md", payload["hookSpecificOutput"]["additionalContext"])
            self.assertEqual(payload["hookSpecificOutput"]["hookEventName"], "SessionStart")
            agy = subprocess.run(
                [sys.executable, str(ROOT / "adapters" / "agy" / "scripts" / "session_start.py"), "agy"],
                input=b"{}\n",
                capture_output=True,
                check=False,
                env=env,
                cwd=str(ROOT),
            )
            self.assertEqual(agy.returncode, 0, agy.stderr.decode())
            agy_payload = json.loads(agy.stdout.decode())
            self.assertIn("memory_search", agy_payload["injectSteps"][0]["userMessage"])


class AdapterFileTests(unittest.TestCase):
    def test_adapter_documents_match_real_extension_points(self):
        opencode = json.loads((ROOT / "adapters" / "opencode" / "opencode.fragment.json").read_text())
        server = opencode["mcp"]["servers"]["dream-memory"]
        self.assertEqual(server["type"], "local")
        self.assertEqual(server["command"][1:], ["-m", "dream_memory.mcp_server"])
        self.assertFalse(server["codemode"])

        pi = json.loads((ROOT / "adapters" / "pi" / "mcp.json").read_text())
        self.assertEqual(pi["mcpServers"]["dream-memory"]["args"], ["-m", "dream_memory.mcp_server"])
        self.assertEqual(pi["mcpServers"]["dream-memory"]["exposure"], "direct")

        generic = json.loads((ROOT / "adapters" / "any" / "mcp.json").read_text())
        self.assertIn("dream-memory", generic["mcpServers"])

        codex = (ROOT / "adapters" / "codex" / "config.fragment.toml").read_text()
        self.assertIn("[mcp_servers.dream-memory]", codex)
        self.assertIn("dream_memory.mcp_server", codex)

        claude_mcp = json.loads((ROOT / "adapters" / "claude" / ".mcp.json").read_text())
        self.assertIn("${CLAUDE_PLUGIN_ROOT}", claude_mcp["mcpServers"]["dream-memory"]["args"][0])
        claude_plugin = json.loads((ROOT / "adapters" / "claude" / ".claude-plugin" / "plugin.json").read_text())
        self.assertEqual(claude_plugin["name"], "dream-memory")
        hooks = json.loads((ROOT / "adapters" / "claude" / "hooks" / "hooks.json").read_text())
        hook = hooks["hooks"]["SessionStart"][0]["hooks"][0]
        self.assertEqual(hook["command"], "python3")
        self.assertIn("${CLAUDE_PLUGIN_ROOT}", hook["args"][0])

        agy = json.loads((ROOT / "adapters" / "agy" / "plugin.json").read_text())
        allowed = {
            "$schema", "name", "displayName", "description", "version", "disabled", "logo",
            "suggestedPrompts", "skills", "author", "homepage", "repository", "license",
            "keywords", "extensions",
        }
        self.assertTrue(set(agy) <= allowed)
        self.assertTrue(re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", agy["name"]))
        self.assertEqual(agy["$schema"], "https://antigravity.google/schemas/v1/plugin.json")
        agy_mcp = json.loads((ROOT / "adapters" / "agy" / "mcp_config.json").read_text())
        self.assertIn("${PLUGIN_ROOT}", agy_mcp["mcpServers"]["dream-memory"]["args"][0])
        agy_hooks = json.loads((ROOT / "adapters" / "agy" / "hooks.json").read_text())
        self.assertIn("SessionStart", agy_hooks["dream-memory"])
        self.assertNotIn("matcher", agy_hooks["dream-memory"]["SessionStart"][0])

        skills = list(ROOT.glob("adapters/**/SKILL.md"))
        self.assertGreaterEqual(len(skills), 3)
        texts = {path.read_text(encoding="utf-8") for path in skills}
        self.assertEqual(len(texts), 1)
        self.assertIn("dream-memory-managed", next(iter(texts)))


class InstallerTests(unittest.TestCase):
    def test_dry_run_writes_nothing_and_apply_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            root = str(Path(tmp) / "memory")
            messages = install("all", home, root, dry_run=True)
            self.assertFalse(home.exists())
            self.assertIn("[opencode]", messages)
            self.assertIn("[dsh]", messages)
            applied = install("all", home, root, dry_run=False)
            self.assertTrue(any(line.startswith("wrote ") for line in applied))
            opencode = json.loads((home / ".config" / "opencode" / "opencode.json").read_text())
            self.assertEqual(
                opencode["mcp"]["servers"]["dream-memory"]["command"][1:],
                ["-m", "dream_memory.mcp_server"],
            )
            self.assertFalse(opencode["mcp"]["servers"]["dream-memory"]["codemode"])
            pi = json.loads((home / ".pi" / "agent" / "mcp.json").read_text())
            self.assertEqual(pi["mcpServers"]["dream-memory"]["env"]["DREAM_MEMORY_ROOT"], root)
            self.assertEqual(pi["mcpServers"]["dream-memory"]["exposure"], "direct")
            codex = (home / ".codex" / "config.toml").read_text()
            self.assertEqual(codex.count("[mcp_servers.dream-memory]"), 1)
            self.assertTrue((home / ".claude" / "skills" / "dream-memory").is_symlink())
            self.assertTrue((home / ".gemini" / "config" / "plugins" / "dream-memory").is_symlink())
            skill = (home / ".agents" / "skills" / "dream-memory" / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("dream-memory-managed", skill)
            again = install("all", home, root, dry_run=False)
            self.assertTrue(any("already linked" in line for line in again))
            self.assertEqual((home / ".codex" / "config.toml").read_text().count("[mcp_servers.dream-memory]"), 1)

            # A hand-written JSONC file is left in place.
            broken = home / ".config" / "opencode" / "opencode.json"
            broken.write_text("{\n  // comment\n}\n", encoding="utf-8")
            skipped = install("opencode", home, root, copy_skill=False)
            self.assertTrue(any("skipped" in line for line in skipped))
            self.assertIn("// comment", broken.read_text(encoding="utf-8"))

            # An unmanaged Codex table is not duplicated.
            codex_path = home / ".codex" / "config.toml"
            codex_path.write_text("[mcp_servers.dream-memory]\ncommand = \"other\"\n", encoding="utf-8")
            guarded = install("codex", home, root, copy_skill=False)
            self.assertTrue(any("without installer markers" in line for line in guarded))
            self.assertEqual(codex_path.read_text().count("command"), 1)

    def test_cli_install_dry_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            buf = StringIO()
            with redirect_stdout(buf):
                code = cli_main(["install", "pi", "--dry-run", "--home", tmp, "--root", str(Path(tmp) / "mem"), "--no-skill"])
            self.assertEqual(code, 0)
            self.assertIn("would write", buf.getvalue())
            self.assertFalse((Path(tmp) / ".pi").exists())


if __name__ == "__main__":
    unittest.main()
