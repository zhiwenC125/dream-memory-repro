"""Tiny YAML-ish frontmatter parser (stdlib only; not a full YAML engine).

Supports the flat key/value + simple list-of-strings shapes used by notes/wiki
in this reproduction. Nested objects are not required for the MVP demo.
"""

from __future__ import annotations

import re
from typing import Any


_FM_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.DOTALL)


def parse(text: str) -> tuple[dict[str, Any], str]:
    m = _FM_RE.match(text)
    if not m:
        return {}, text
    meta: dict[str, Any] = {}
    body = m.group(2)
    current_list_key: str | None = None
    for raw in m.group(1).splitlines():
        line = raw.rstrip()
        if not line.strip() or line.strip().startswith("#"):
            continue
        list_item = re.match(r"^(\s*)-\s+(.*)$", line)
        if list_item and current_list_key is not None:
            meta.setdefault(current_list_key, [])
            if not isinstance(meta[current_list_key], list):
                meta[current_list_key] = []
            meta[current_list_key].append(_scalar(list_item.group(2).strip()))
            continue
        kv = re.match(r"^([A-Za-z0-9_]+):\s*(.*)$", line)
        if not kv:
            current_list_key = None
            continue
        key, val = kv.group(1), kv.group(2).strip()
        if val == "" or val == "[]":
            meta[key] = [] if val == "[]" else []
            current_list_key = key
            continue
        if val.startswith("[") and val.endswith("]"):
            inner = val[1:-1].strip()
            meta[key] = (
                [_scalar(x.strip()) for x in inner.split(",") if x.strip()]
                if inner
                else []
            )
            current_list_key = None
            continue
        meta[key] = _scalar(val)
        current_list_key = None
    return meta, body


def dump(meta: dict[str, Any], body: str) -> str:
    lines = ["---"]
    for key, val in meta.items():
        if isinstance(val, list):
            if not val:
                lines.append(f"{key}: []")
            elif all(isinstance(x, (str, int, float, bool)) or x is None for x in val):
                # Prefer inline for short tag lists; block for sources.
                if key in ("sources", "tags") and (
                    key == "sources" or len(val) > 3 or any("," in str(x) for x in val)
                ):
                    lines.append(f"{key}:")
                    for item in val:
                        lines.append(f"  - {_fmt_scalar(item)}")
                else:
                    joined = ", ".join(_fmt_scalar(x) for x in val)
                    lines.append(f"{key}: [{joined}]")
            else:
                lines.append(f"{key}:")
                for item in val:
                    lines.append(f"  - {_fmt_scalar(item)}")
        else:
            lines.append(f"{key}: {_fmt_scalar(val)}")
    lines.append("---")
    body = body if body.endswith("\n") or body == "" else body + "\n"
    if body and not body.startswith("\n"):
        return "\n".join(lines) + "\n" + body
    return "\n".join(lines) + "\n" + body


def _scalar(s: str) -> Any:
    if s in ("true", "True"):
        return True
    if s in ("false", "False"):
        return False
    if s in ("null", "None", "~"):
        return None
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if re.fullmatch(r"-?\d+\.\d+", s):
        return float(s)
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    return s


def _fmt_scalar(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    s = str(v)
    if any(c in s for c in ":#[]{},\n") or s == "":
        return '"' + s.replace('"', '\\"') + '"'
    return s
