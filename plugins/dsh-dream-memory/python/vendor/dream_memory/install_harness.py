"""Write the config or plugin link each harness actually loads.

The memory engine stays in this package. This module only records how to
start `python -m dream_memory.mcp_server` in the place that harness documents.

  python -m dream_memory.install_harness opencode
  python -m dream_memory.install_harness all --dry-run
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

BEGIN = "# BEGIN dream-memory (managed by python -m dream_memory.install_harness)"
END = "# END dream-memory"
HARNESSES = ("opencode", "agy", "claude", "codex", "pi", "dsh", "any")


def user_home(explicit: str = "") -> Path:
    if explicit:
        return Path(explicit).expanduser()
    override = os.environ.get("DREAM_MEMORY_INSTALL_HOME", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home()


def memory_root_path(explicit: str = "") -> str:
    if explicit:
        return str(Path(explicit).expanduser())
    env = os.environ.get("DREAM_MEMORY_ROOT", "").strip()
    if env:
        return str(Path(env).expanduser())
    return str(Path.home() / ".dream-memory")


def checkout_root() -> Path | None:
    import dream_memory

    candidate = Path(dream_memory.__file__).resolve().parent.parent
    marker = candidate / "adapters" / "claude" / ".claude-plugin" / "plugin.json"
    if marker.exists() and (candidate / "pyproject.toml").exists():
        return candidate
    return None


def server_env(root: str) -> dict[str, str]:
    env = {"DREAM_MEMORY_ROOT": root}
    checkout = checkout_root()
    if checkout is not None:
        env["PYTHONPATH"] = str(checkout)
    return env


def _load_json(path: Path) -> tuple[dict | None, str]:
    if not path.exists():
        return {}, "missing"
    raw = path.read_text(encoding="utf-8")
    if not raw.strip():
        return {}, "empty"
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None, "jsonc"
    if not isinstance(data, dict):
        return None, "not-object"
    return data, "ok"


def _write_json(path: Path, data: dict, dry_run: bool) -> None:
    if dry_run:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _merge_server(path: Path, container: str, entry: dict, dry_run: bool) -> str:
    data, status = _load_json(path)
    if data is None:
        snippet = path.with_name(path.stem + ".dream-memory.json")
        _write_json(snippet, {container: {"dream-memory": entry}}, dry_run)
        verb = "would write" if dry_run else "wrote"
        return f"skipped {path} ({status}); {verb} snippet {snippet}"
    block = data.get(container)
    if not isinstance(block, dict):
        block = {}
    block["dream-memory"] = entry
    data[container] = block
    _write_json(path, data, dry_run)
    return f"{'would write' if dry_run else 'wrote'} {path}"


def _toml_string(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _codex_block(root: str) -> str:
    env = server_env(root)
    lines = [
        BEGIN,
        "[mcp_servers.dream-memory]",
        f"command = {_toml_string(sys.executable)}",
        'args = ["-m", "dream_memory.mcp_server"]',
        "startup_timeout_sec = 20",
        "tool_timeout_sec = 180",
        "",
        "[mcp_servers.dream-memory.env]",
    ]
    for key, value in env.items():
        lines.append(f"{key} = {_toml_string(value)}")
    lines.append(END)
    return "\n".join(lines) + "\n"


def _merge_codex(path: Path, root: str, dry_run: bool) -> str:
    block = _codex_block(root)
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    if "[mcp_servers.dream-memory]" in existing and BEGIN not in existing:
        return f"skipped {path}; a dream-memory table is already there without installer markers"
    if BEGIN in existing and END in existing:
        pre, rest = existing.split(BEGIN, 1)
        _, post = rest.split(END, 1)
        post = post.lstrip("\n")
        updated = pre.rstrip() + "\n\n" + block + (("\n" + post) if post else "")
    else:
        sep = "\n" if existing and not existing.endswith("\n") else ""
        extra = "\n" if existing.strip() else ""
        updated = existing + sep + extra + block
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(updated, encoding="utf-8")
    return f"{'would write' if dry_run else 'wrote'} {path}"


def _link_plugin(dest: Path, source: Path, dry_run: bool) -> str:
    if dest.is_symlink():
        current = dest.resolve()
        if current == source.resolve():
            return f"already linked {dest} -> {source}"
        return f"skipped {dest}; it already points at {current}"
    if dest.exists():
        return f"skipped {dest}; a real directory is already there"
    if dry_run:
        return f"would link {dest} -> {source}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.symlink_to(source, target_is_directory=True)
    return f"linked {dest} -> {source}"


def _copy_skill(home: Path, source: Path, dry_run: bool) -> str:
    dest = home / ".agents" / "skills" / "dream-memory"
    target = dest / "SKILL.md"
    text = source.read_text(encoding="utf-8")
    if target.exists():
        current = target.read_text(encoding="utf-8")
        if "dream-memory-managed" not in current:
            return f"skipped {target}; it was not written by this installer"
        if current == text:
            return f"already present {target}"
    if dry_run:
        return f"would write {target}"
    dest.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return f"wrote {target}"


def _stdio_entry(root: str) -> dict:
    return {
        "command": sys.executable,
        "args": ["-m", "dream_memory.mcp_server"],
        "env": server_env(root),
    }


def install_opencode(home: Path, root: str, dry_run: bool = False) -> list[str]:
    entry = {
        "type": "local",
        "command": [sys.executable, "-m", "dream_memory.mcp_server"],
        "environment": server_env(root),
        "timeout": {"catalog": 20000, "execution": 180000},
        "codemode": False,
    }
    path = home / ".config" / "opencode" / "opencode.json"
    data, status = _load_json(path)
    if data is None:
        snippet = path.with_name("opencode.dream-memory.json")
        _write_json(snippet, {"mcp": {"servers": {"dream-memory": entry}}}, dry_run)
        verb = "would write" if dry_run else "wrote"
        return [f"skipped {path} ({status}); {verb} snippet {snippet}"]
    mcp = data.get("mcp")
    if not isinstance(mcp, dict):
        mcp = {}
    servers = mcp.get("servers")
    if not isinstance(servers, dict):
        servers = {}
    servers["dream-memory"] = entry
    mcp["servers"] = servers
    data["mcp"] = mcp
    if "$schema" not in data:
        data["$schema"] = "https://opencode.ai/config.json"
    _write_json(path, data, dry_run)
    return [f"{'would write' if dry_run else 'wrote'} {path}"]


def install_agy(home: Path, root: str, dry_run: bool = False) -> list[str]:
    checkout = checkout_root()
    if checkout is not None:
        source = checkout / "adapters" / "agy"
        return [_link_plugin(home / ".gemini" / "config" / "plugins" / "dream-memory", source, dry_run)]
    entry = _stdio_entry(root)
    entry["timeoutSeconds"] = 180
    path = home / ".gemini" / "config" / "mcp_config.json"
    return [_merge_server(path, "mcpServers", entry, dry_run)]


def install_claude(home: Path, root: str, dry_run: bool = False) -> list[str]:
    checkout = checkout_root()
    lines = []
    if checkout is not None:
        source = checkout / "adapters" / "claude"
        lines.append(_link_plugin(home / ".claude" / "skills" / "dream-memory", source, dry_run))
    else:
        lines.append("claude plugin directory is in the git clone (adapters/claude); this install has no checkout")
    command = " ".join([sys.executable, "-m", "dream_memory.mcp_server"])
    lines.append(
        "optional, if you do not want the skills-directory plugin: "
        f"claude mcp add --scope user --transport stdio dream-memory -e DREAM_MEMORY_ROOT={root} -- {command}"
    )
    lines.append(f"memory root for that command: DREAM_MEMORY_ROOT={root}")
    return lines


def install_codex(home: Path, root: str, dry_run: bool = False) -> list[str]:
    return [_merge_codex(home / ".codex" / "config.toml", root, dry_run)]


def install_pi(home: Path, root: str, dry_run: bool = False) -> list[str]:
    entry = _stdio_entry(root)
    entry["timeout"] = 180
    entry["exposure"] = "direct"
    entry["description"] = "Long-term Dream memory: search, read, write notes, dream, and roll back."
    return [_merge_server(home / ".pi" / "agent" / "mcp.json", "mcpServers", entry, dry_run)]


def install_dsh(home: Path, root: str, dry_run: bool = False) -> list[str]:
    del dry_run
    del home, root
    return [
        "dsh plugin --profile headless add https://github.com/zhiwenC125/dream-memory-repro/releases/download/dsh-dream-memory-v0.1.0/dsh-dream-memory-0.1.0.tgz",
        "DeepSeek Harness keeps its own default directory ~/.dsh/dream-memory. Set DREAM_MEMORY_ROOT to share ~/.dream-memory.",
    ]


def install_any(home: Path, root: str, dry_run: bool = False) -> list[str]:
    del dry_run
    del home
    example = {
        "mcpServers": {
            "dream-memory": _stdio_entry(root),
        }
    }
    return [
        "No adapter required. Point any MCP client at this stdio server:",
        json.dumps(example, indent=2, ensure_ascii=False),
        "Or call the CLI: python -m dream_memory search --query TEXT",
        "python -m dream_memory note --title TITLE --claim TEXT",
        "python -m dream_memory injected",
        "python -m dream_memory dream",
    ]


_INSTALLERS = {
    "opencode": install_opencode,
    "agy": install_agy,
    "claude": install_claude,
    "codex": install_codex,
    "pi": install_pi,
    "dsh": install_dsh,
    "any": install_any,
}


def install(harness: str, home: Path, root: str, copy_skill: bool = True, dry_run: bool = False) -> list[str]:
    names = HARNESSES if harness == "all" else (harness,)
    lines: list[str] = []
    for name in names:
        lines.append(f"[{name}]")
        lines.extend(_INSTALLERS[name](home, root, dry_run))
    if copy_skill and harness != "dsh":
        checkout = checkout_root()
        if checkout is not None:
            lines.append(_copy_skill(home, checkout / "adapters" / "skill" / "dream-memory" / "SKILL.md", dry_run))
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dream-memory-install", description="Register dream-memory with a coding harness")
    parser.add_argument("harness", choices=[*HARNESSES, "all"])
    parser.add_argument("--dry-run", action="store_true", help="Print the paths and do not write")
    parser.add_argument("--root", default="", help="Memory directory written into the harness config")
    parser.add_argument("--home", default="", help="Home directory to write into (default: $HOME)")
    parser.add_argument("--no-skill", action="store_true", help="Do not copy the shared skill into ~/.agents/skills")
    args = parser.parse_args(argv)
    home = user_home(args.home)
    root = memory_root_path(args.root)
    lines = install(args.harness, home, root, copy_skill=not args.no_skill, dry_run=args.dry_run)
    prefix = "dry-run " if args.dry_run else ""
    print(f"{prefix}home={home} root={root}")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
