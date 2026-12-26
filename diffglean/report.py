"""Render a parsed diff as a terminal table, JSON, or Markdown."""

from __future__ import annotations

import json

from .parser import DiffSummary, FileDiff

KIND_ORDER = ("code", "tests", "docs", "config", "other")
STATUS_MARK = {"added": "A", "modified": "M", "deleted": "D", "renamed": "R"}


def _file_label(file_diff: FileDiff) -> str:
    if file_diff.status == "renamed" and file_diff.old_path:
        return f"{file_diff.old_path} -> {file_diff.path}"
    return file_diff.path


def render_text(summary: DiffSummary, top: int = 5) -> str:
    """Plain-English summary for a terminal."""
    if not summary.files:
        return "No changes in this diff.\n"

    lines: list[str] = []
    file_word = "file" if len(summary.files) == 1 else "files"
    lines.append(
        f"{len(summary.files)} {file_word} changed, "
        f"+{summary.total_added} / -{summary.total_removed} lines.")
    lines.append("")

    groups = summary.by_kind()
    for kind in KIND_ORDER:
        group = groups.get(kind)
        if not group:
            continue
        added = sum(f.added for f in group)
        removed = sum(f.removed for f in group)
        lines.append(f"{kind} ({len(group)} file(s), +{added} / -{removed})")
        width = max(len(_file_label(f)) for f in group)
        for file_diff in group:
            mark = STATUS_MARK.get(file_diff.status, "M")
            suffix = "  [binary]" if file_diff.binary else ""
            lines.append(
                f"  {mark} {_file_label(file_diff):<{width}}  "
                f"+{file_diff.added:<5} -{file_diff.removed:<5}{suffix}")
        lines.append("")

    hunks = summary.biggest_hunks(top)
    if hunks and top > 0:
        lines.append(f"Biggest hunks (top {len(hunks)})")
        for file_diff, hunk in hunks:
            where = f"{file_diff.path} @@ -{hunk.old_start} +{hunk.new_start} @@"
            context = f"  {hunk.header}" if hunk.header else ""
            lines.append(
                f"  {hunk.changed:>5} lines  {where} "
                f"(+{hunk.added} / -{hunk.removed}){context}")
        lines.append("")

    risks = summary.risks()
    if risks:
        lines.append("Worth a second look")
        for risk in risks:
            lines.append(f"  [{risk.flag}] {risk.path}: {risk.detail}")
    else:
        lines.append("Worth a second look: nothing flagged.")
    return "\n".join(lines) + "\n"


def summary_to_dict(summary: DiffSummary, top: int = 5) -> dict:
    """The JSON shape. Stable keys; safe to script against."""
    return {
        "files_changed": len(summary.files),
        "lines_added": summary.total_added,
        "lines_removed": summary.total_removed,
        "by_kind": {
            kind: {
                "files": len(group),
                "lines_added": sum(f.added for f in group),
                "lines_removed": sum(f.removed for f in group),
            }
            for kind, group in summary.by_kind().items()
        },
        "files": [
            {
                "path": f.path,
                "old_path": f.old_path,
                "status": f.status,
                "kind": f.kind,
                "lines_added": f.added,
                "lines_removed": f.removed,
                "binary": f.binary,
                "mode_change": list(f.mode_change) if f.mode_change else None,
                "hunks": len(f.hunks),
                "new_todos": f.new_todos,
            }
            for f in summary.files
        ],
        "biggest_hunks": [
            {
                "path": f.path,
                "old_start": h.old_start,
                "new_start": h.new_start,
                "header": h.header,
                "lines_added": h.added,
                "lines_removed": h.removed,
            }
            for f, h in summary.biggest_hunks(top)
        ],
        "risks": [
            {"flag": r.flag, "path": r.path, "detail": r.detail}
            for r in summary.risks()
        ],
    }


def render_json(summary: DiffSummary, top: int = 5) -> str:
    """Machine-readable summary, pretty-printed."""
    return json.dumps(summary_to_dict(summary, top), indent=2) + "\n"


def render_markdown(summary: DiffSummary, top: int = 5) -> str:
    """Markdown sized for pasting into a pull-request comment."""
    if not summary.files:
        return "No changes in this diff.\n"

    lines = [
        f"**{len(summary.files)} file(s) changed, "
        f"+{summary.total_added} / -{summary.total_removed} lines**",
        "",
        "| File | Kind | Status | Added | Removed |",
        "| --- | --- | --- | ---: | ---: |",
    ]
    ordered = sorted(summary.files, key=lambda f: f.changed, reverse=True)
    for file_diff in ordered:
        label = _file_label(file_diff).replace("|", "\\|")
        if file_diff.binary:
            label += " (binary)"
        lines.append(
            f"| `{label}` | {file_diff.kind} | {file_diff.status} | "
            f"{file_diff.added} | {file_diff.removed} |")

    risks = summary.risks()
    lines.append("")
    if risks:
        lines.append("**Worth a second look**")
        lines.append("")
        for risk in risks:
            lines.append(f"- `[{risk.flag}]` `{risk.path}`: {risk.detail}")
    else:
        lines.append("Worth a second look: nothing flagged.")
    return "\n".join(lines) + "\n"
