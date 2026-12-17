"""Paraphrase-tolerant failure -> wiki instruction reflection."""

from __future__ import annotations

import re


def set_mode(text: str, mode: str) -> str:
    if re.search(r"^mode:\s*\w+", text, re.I | re.M):
        return re.sub(r"^mode:\s*\w+", f"Mode: {mode}", text, count=1, flags=re.I | re.M)
    return f"Mode: {mode}\n\n" + text.lstrip()


def infer_org_mode_from_failure(failure: dict) -> tuple[str | None, list[str]]:
    kind = str(failure.get("kind") or failure.get("type") or "")
    detail = str(failure.get("detail") or failure.get("message") or "")
    blob = f"{kind} {detail}".lower()
    lessons: list[str] = []
    mode: str | None = None

    if any(p in blob for p in (
        "each person", "per person", "around each person", "one page per person",
        "organize memory around each person", "by person", "per-person",
    )):
        mode = "per_person"
        lessons.append("- Organize memory around people: one wiki page per person (Mode: per_person).")
        lessons.append("- Do not dump many people into one combined table page.")
    elif any(p in blob for p in (
        "timeline", "chronological", "by time", "by date", "time order",
        "organize by timeline", "along a timeline",
    )):
        mode = "by_timeline"
        lessons.append("- Organize memory along a timeline: group notes by date/period (Mode: by_timeline).")
        lessons.append("- Prefer time-ordered pages over a single undifferentiated dump.")

    overwriteish = any(p in blob for p in (
        "overwrite", "overwrote", "replaced earlier", "later edits replaced",
        "combined table", "shared table", "shared page", "one combined",
        "several writers", "multiple writers", "multiple agents", "concurrent",
        "mutually overwrote", "wiped", "clobbered",
    ))
    missing_terms = any(p in blob for p in (
        "left out", "missing", "payment date", "fee amount", "verbatim",
        "clause", "incomplete", "coverage",
    ))
    if overwriteish or (missing_terms and ("table" in blob or "writers" in blob or "edits" in blob)):
        if mode is None:
            mode = "per_entity"
        lessons.append("- One entity -> one wiki page (never dump many entities into one combined / shared table).")
        lessons.append("- Single writer per page (owners / write_mode=single_writer); others submit patch proposals.")
        if missing_terms or "payment" in blob or "fee" in blob or "date" in blob or "amount" in blob:
            lessons.append("- Quote critical facts (numbers, dates, amounts, fees) word-for-word in a Terms (verbatim) region; do not paraphrase them away in a summary table.")

    if not lessons:
        lessons.append(
            f"- Review failure signal and tighten wiki construction for: {failure.get("id", kind) or "unspecified"}."
        )
    return mode, lessons


def apply_reflection(failure: dict, current_instructions: str) -> str:
    mode, lessons = infer_org_mode_from_failure(failure)
    kind = str(failure.get("kind") or failure.get("type") or "")
    text = current_instructions
    if mode:
        text = set_mode(text, mode)
    marker = "<!-- dream:evolved-instructions -->"
    block = (
        f"\n{marker}\n"
        f"## Evolved instructions (from eval failure)\n"
        f"Source failure: {failure.get("id", kind) or "unknown"}\n"
        + "\n".join(lessons)
        + f"\n<!-- /dream:evolved-instructions -->\n"
    )
    if marker in text:
        pattern = re.compile(
            re.escape(marker) + r".*?<!-- /dream:evolved-instructions -->\n?",
            re.DOTALL,
        )
        return pattern.sub(block.lstrip("\n"), text, count=1)
    return text.rstrip() + "\n" + block
