"""Parsing and classifying unified diffs.

The parser is deliberately small and forgiving: it understands the shape
``git diff`` and ``git format-patch`` produce (plus plain ``diff -u``
output) and ignores anything it does not recognise inside a file section,
because real-world diffs carry commit messages, index lines and other
noise that a reviewer does not need summarised.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

# A single file changing more than this many lines is hard to review in
# one sitting, so it earns a risk flag. Override with --huge-threshold.
DEFAULT_HUGE_THRESHOLD = 500

CODE_EXTENSIONS = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".go", ".rs",
    ".java", ".kt", ".kts", ".c", ".h", ".cpp", ".hpp", ".cs", ".rb",
    ".php", ".swift", ".scala", ".sh", ".bash", ".zsh", ".lua", ".pl",
    ".ex", ".exs", ".erl", ".hs", ".ml", ".vue", ".svelte", ".sql",
}
DOC_EXTENSIONS = {".md", ".rst", ".txt", ".adoc", ".tex", ".org"}
CONFIG_EXTENSIONS = {
    ".toml", ".yaml", ".yml", ".json", ".ini", ".cfg", ".conf", ".env",
    ".xml", ".properties", ".gradle", ".tf", ".tfvars",
}
CONFIG_NAMES = {
    "dockerfile", "makefile", ".gitignore", ".gitattributes",
    ".editorconfig", "jenkinsfile", "vagrantfile", "procfile",
    "requirements.txt", "package.json", "package-lock.json",
    "yarn.lock", "poetry.lock", "cargo.lock", "go.mod", "go.sum",
    "tsconfig.json", ".eslintrc", ".prettierrc",
}
TEST_DIR_NAMES = {"tests", "test", "__tests__", "spec", "specs", "fixtures"}
TODO_PATTERN = re.compile(r"\b(TODO|FIXME|XXX|HACK)\b")
HUNK_PATTERN = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")


class DiffParseError(ValueError):
    """Raised when the input does not look like a unified diff at all."""


@dataclass
class Hunk:
    """One @@ ... @@ block inside a file diff."""

    old_start: int
    new_start: int
    header: str = ""
    added: int = 0
    removed: int = 0

    @property
    def changed(self) -> int:
        """Total lines touched by this hunk."""
        return self.added + self.removed


@dataclass
class FileDiff:
    """Everything worth knowing about one file in a diff."""

    path: str
    old_path: str | None = None
    status: str = "modified"  # added | modified | deleted | renamed
    added: int = 0
    removed: int = 0
    binary: bool = False
    mode_change: tuple[str, str] | None = None
    hunks: list[Hunk] = field(default_factory=list)
    new_todos: list[str] = field(default_factory=list)

    @property
    def changed(self) -> int:
        """Total lines added plus removed."""
        return self.added + self.removed

    @property
    def kind(self) -> str:
        """Classify the file as code, tests, docs, config or other."""
        return classify(self.path)


@dataclass
class DiffSummary:
    """A whole parsed diff, ready to render."""

    files: list[FileDiff]
    huge_threshold: int = DEFAULT_HUGE_THRESHOLD

    @property
    def total_added(self) -> int:
        return sum(f.added for f in self.files)

    @property
    def total_removed(self) -> int:
        return sum(f.removed for f in self.files)

    def by_kind(self) -> dict[str, list[FileDiff]]:
        """Group files by kind, biggest churn first inside each group."""
        groups: dict[str, list[FileDiff]] = {}
        for file_diff in self.files:
            groups.setdefault(file_diff.kind, []).append(file_diff)
        for group in groups.values():
            group.sort(key=lambda f: f.changed, reverse=True)
        return groups

    def biggest_hunks(self, limit: int) -> list[tuple[FileDiff, Hunk]]:
        """The largest hunks across the whole diff, largest first."""
        pairs = [(f, h) for f in self.files for h in f.hunks]
        pairs.sort(key=lambda pair: pair[1].changed, reverse=True)
        return pairs[:limit]

    def risks(self) -> list[Risk]:
        """All risk flags that fired, in a stable order."""
        return find_risks(self.files, self.huge_threshold)


@dataclass(frozen=True)
class Risk:
    """One risk flag that fired for one file."""

    flag: str
    path: str
    detail: str


RISK_FLAGS = ("deleted-tests", "new-todo", "binary", "huge-file", "mode-change")


def classify(path: str) -> str:
    """Bucket a path into code / tests / docs / config / other.

    Tests win over code: ``tests/test_api.py`` is a test first and Python
    second, which is how a reviewer thinks about it too.
    """
    posix = PurePosixPath(path)
    parts = [part.lower() for part in posix.parts]
    name = posix.name.lower()
    suffix = posix.suffix.lower()

    if (
        any(part in TEST_DIR_NAMES for part in parts[:-1])
        or name.startswith(("test_", "test-"))
        or name.endswith(("_test.py", "_test.go", ".test.js", ".test.ts",
                          ".spec.js", ".spec.ts", "_spec.rb"))
        or name == "conftest.py"
    ):
        return "tests"
    if suffix in DOC_EXTENSIONS or parts[:1] == ["docs"]:
        return "docs"
    if suffix in CONFIG_EXTENSIONS or name in CONFIG_NAMES:
        return "config"
    if suffix in CODE_EXTENSIONS:
        return "code"
    return "other"


def find_risks(files: list[FileDiff], huge_threshold: int) -> list[Risk]:
    """Flag the things a reviewer would want pointed at first."""
    risks: list[Risk] = []
    for file_diff in files:
        if file_diff.status == "deleted" and file_diff.kind == "tests":
            risks.append(Risk("deleted-tests", file_diff.path,
                              "test file deleted"))
        if file_diff.new_todos:
            count = len(file_diff.new_todos)
            risks.append(Risk("new-todo", file_diff.path,
                              f"{count} new TODO/FIXME marker(s)"))
        if file_diff.binary:
            risks.append(Risk("binary", file_diff.path,
                              "binary file changed (contents not reviewable)"))
        if file_diff.changed >= huge_threshold:
            risks.append(Risk(
                "huge-file", file_diff.path,
                f"{file_diff.changed} lines changed in one file "
                f"(threshold {huge_threshold})"))
        if file_diff.mode_change:
            old, new = file_diff.mode_change
            risks.append(Risk("mode-change", file_diff.path,
                              f"file mode {old} -> {new}"))
    return risks


def _strip_prefix(path: str) -> str:
    """Turn ``a/src/app.py`` / ``b/src/app.py`` into ``src/app.py``."""
    path = path.strip().strip('"')
    if path == "/dev/null":
        return path
    if path[:2] in ("a/", "b/"):
        return path[2:]
    return path


def parse_diff(text: str, huge_threshold: int = DEFAULT_HUGE_THRESHOLD) -> DiffSummary:
    """Parse unified-diff text into a :class:`DiffSummary`.

    An empty (or whitespace-only) diff is a valid, boring answer: zero
    files. Non-empty text with no recognisable file headers raises
    :class:`DiffParseError`, because silently summarising garbage as
    "no changes" is how a CI check passes when it should not.
    """
    files: list[FileDiff] = []
    current: FileDiff | None = None
    current_hunk: Hunk | None = None
    in_binary_patch = False

    def start_file(path: str, old_path: str | None = None) -> FileDiff:
        nonlocal current, current_hunk, in_binary_patch
        current = FileDiff(path=path, old_path=old_path)
        files.append(current)
        current_hunk = None
        in_binary_patch = False
        return current

    for line in text.splitlines():
        if line.startswith("diff --git "):
            # diff --git a/old.py b/new.py  (paths may contain spaces;
            # git quotes those, and the ---/+++ lines below correct us)
            rest = line[len("diff --git "):]
            match = re.match(r'"?a/(.+?)"? "?b/(.+)"?$', rest)
            if match:
                old, new = match.group(1), match.group(2)
                start_file(new, old_path=old if old != new else None)
            else:
                start_file(rest.strip())
            continue

        if line.startswith("--- ") and (current is None or current_hunk is not None
                                        or current.added or current.removed):
            # Start of a plain `diff -u` file section (no diff --git line).
            # The +++ line that follows gives the real path.
            start_file(_strip_prefix(line[4:].split("\t")[0]))
            continue

        if current is None:
            continue  # commit message / format-patch headers

        if line.startswith("--- "):
            old = _strip_prefix(line[4:].split("\t")[0])
            if old == "/dev/null":
                current.status = "added"
            elif current.old_path is None and old != current.path:
                current.old_path = old
            continue
        if line.startswith("+++ "):
            new = _strip_prefix(line[4:].split("\t")[0])
            if new == "/dev/null":
                current.status = "deleted"
                if current.old_path:
                    current.path = current.old_path
            else:
                current.path = new
            continue
        if line.startswith("new file mode "):
            current.status = "added"
            continue
        if line.startswith("deleted file mode "):
            current.status = "deleted"
            continue
        if line.startswith("rename from "):
            current.old_path = line[len("rename from "):].strip()
            current.status = "renamed"
            continue
        if line.startswith("rename to "):
            current.path = line[len("rename to "):].strip()
            current.status = "renamed"
            continue
        if line.startswith("copy from "):
            current.old_path = line[len("copy from "):].strip()
            continue
        if line.startswith("copy to "):
            current.path = line[len("copy to "):].strip()
            current.status = "added"
            continue
        if line.startswith("old mode "):
            old_mode = line[len("old mode "):].strip()
            current.mode_change = (old_mode, old_mode)
            continue
        if line.startswith("new mode "):
            new_mode = line[len("new mode "):].strip()
            old_mode = current.mode_change[0] if current.mode_change else "?"
            current.mode_change = (old_mode, new_mode)
            continue
        if line.startswith("Binary files ") or line.startswith("GIT binary patch"):
            current.binary = True
            in_binary_patch = True
            continue
        if in_binary_patch:
            continue  # base85 blobs are not lines anyone reviews

        hunk_match = HUNK_PATTERN.match(line)
        if hunk_match:
            current_hunk = Hunk(
                old_start=int(hunk_match.group(1)),
                new_start=int(hunk_match.group(3)),
                header=hunk_match.group(5).strip(),
            )
            current.hunks.append(current_hunk)
            continue

        if current_hunk is None:
            continue
        if line.startswith("+"):
            current.added += 1
            current_hunk.added += 1
            if TODO_PATTERN.search(line[1:]):
                current.new_todos.append(line[1:].strip())
        elif line.startswith("-"):
            current.removed += 1
            current_hunk.removed += 1
        # Context lines and "\ No newline at end of file" need no counting.

    # A mode_change recorded with old == new is not a change at all
    # (can happen when only one of the two lines was present).
    for file_diff in files:
        if file_diff.mode_change and file_diff.mode_change[0] == file_diff.mode_change[1]:
            file_diff.mode_change = None
        if file_diff.status == "deleted" and file_diff.old_path:
            file_diff.path = file_diff.old_path

    if not files and text.strip():
        raise DiffParseError(
            "input does not look like a unified diff "
            "(no 'diff --git' or '---'/'+++' file headers found)")
    return DiffSummary(files=files, huge_threshold=huge_threshold)
