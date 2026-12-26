"""Tests for diffglean, using small hand-written diff fixtures."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from diffglean.cli import main
from diffglean.parser import DiffParseError, classify, parse_diff
from diffglean.report import render_json, render_markdown, render_text

SAMPLE = (Path(__file__).resolve().parents[1] / "examples" / "sample.diff"
          ).read_text(encoding="utf-8")

SIMPLE = """\
diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -1,2 +1,3 @@
 keep
-old
+new
+extra
"""


def test_simple_counts():
    summary = parse_diff(SIMPLE)
    assert len(summary.files) == 1
    f = summary.files[0]
    assert (f.path, f.status, f.added, f.removed) == ("app.py", "modified", 2, 1)
    assert summary.total_added == 2 and summary.total_removed == 1


def test_sample_grouping_and_risks():
    summary = parse_diff(SAMPLE)
    assert len(summary.files) == 5
    kinds = {f.path: f.kind for f in summary.files}
    assert kinds["src/auth.py"] == "code"
    assert kinds["tests/test_auth.py"] == "tests"
    assert kinds["docs/guide.md"] == "docs"
    flags = {(r.flag, r.path) for r in summary.risks()}
    assert ("new-todo", "src/auth.py") in flags
    assert ("deleted-tests", "tests/test_auth.py") in flags
    assert ("binary", "assets/logo.png") in flags
    assert ("mode-change", "scripts/deploy.sh") in flags


def test_deleted_file_keeps_old_path():
    summary = parse_diff(SAMPLE)
    deleted = [f for f in summary.files if f.status == "deleted"]
    assert [f.path for f in deleted] == ["tests/test_auth.py"]


def test_new_and_renamed_files():
    text = """\
diff --git a/new.py b/new.py
new file mode 100644
--- /dev/null
+++ b/new.py
@@ -0,0 +1 @@
+print("hi")
diff --git a/old_name.py b/new_name.py
similarity index 90%
rename from old_name.py
rename to new_name.py
--- a/old_name.py
+++ b/new_name.py
@@ -1 +1 @@
-x = 1
+x = 2
"""
    summary = parse_diff(text)
    assert summary.files[0].status == "added"
    renamed = summary.files[1]
    assert renamed.status == "renamed"
    assert (renamed.old_path, renamed.path) == ("old_name.py", "new_name.py")


def test_plain_unified_diff_without_git_header():
    text = """\
--- a/notes.txt
+++ b/notes.txt
@@ -1 +1 @@
-hello
+hello world
"""
    summary = parse_diff(text)
    assert len(summary.files) == 1
    assert summary.files[0].path == "notes.txt"
    assert summary.files[0].kind == "docs"


def test_format_patch_headers_are_ignored():
    text = "From abc123 Mon Sep 17 00:00:00 2001\nSubject: [PATCH] fix\n\n---\n" + SIMPLE
    summary = parse_diff(text)
    assert [f.path for f in summary.files] == ["app.py"]


def test_empty_diff_is_zero_files_not_an_error():
    assert parse_diff("").files == []
    assert parse_diff("   \n\n").files == []
    assert "No changes" in render_text(parse_diff(""))


def test_garbage_input_raises():
    with pytest.raises(DiffParseError):
        parse_diff("this is just some prose\nwith no diff in it\n")


def test_huge_file_flag_and_threshold():
    big = "diff --git a/big.py b/big.py\n--- a/big.py\n+++ b/big.py\n@@ -0,0 +1,6 @@\n" + "".join(
        f"+line {i}\n" for i in range(6))
    assert parse_diff(big, huge_threshold=5).risks()[0].flag == "huge-file"
    assert parse_diff(big, huge_threshold=100).risks() == []


def test_todo_only_counts_added_lines():
    text = SIMPLE.replace("+new", "-# TODO: already gone").replace("+extra", "+fine")
    # the TODO is on a removed line here, so nothing should flag
    assert parse_diff(text).risks() == []


def test_biggest_hunks_sorted():
    summary = parse_diff(SAMPLE)
    hunks = summary.biggest_hunks(2)
    assert hunks[0][1].changed >= hunks[1][1].changed
    assert hunks[0][0].path == "tests/test_auth.py"


@pytest.mark.parametrize("path,kind", [
    ("src/main.rs", "code"),
    ("tests/test_api.py", "tests"),
    ("src/api.test.ts", "tests"),
    ("conftest.py", "tests"),
    ("README.md", "docs"),
    ("docs/setup.rst", "docs"),
    ("pyproject.toml", "config"),
    (".github/workflows/ci.yml", "config"),
    ("Dockerfile", "config"),
    ("assets/logo.png", "other"),
])
def test_classify(path, kind):
    assert classify(path) == kind


def test_json_shape():
    data = json.loads(render_json(parse_diff(SAMPLE)))
    assert data["files_changed"] == 5
    assert data["by_kind"]["code"]["files"] >= 1
    assert {r["flag"] for r in data["risks"]} >= {"deleted-tests", "binary"}
    assert data["biggest_hunks"]


def test_markdown_table_and_risks():
    md = render_markdown(parse_diff(SAMPLE))
    assert "| `src/auth.py` | code | modified |" in md
    assert "[deleted-tests]" in md


def test_text_output_mentions_groups():
    out = render_text(parse_diff(SAMPLE))
    assert "5 files changed" in out
    assert "Worth a second look" in out
    assert "[mode-change] scripts/deploy.sh" in out


def _write(tmp_path, text=SAMPLE):
    path = tmp_path / "change.diff"
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_cli_file_input(tmp_path, capsys):
    assert main([_write(tmp_path)]) == 0
    assert "5 files changed" in capsys.readouterr().out


def test_cli_stdin(monkeypatch, capsys):
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO(SIMPLE))
    assert main([]) == 0
    assert "1 file changed" in capsys.readouterr().out


def test_cli_missing_file_is_exit_2(tmp_path, capsys):
    assert main([str(tmp_path / "nope.diff")]) == 2
    assert "no such file" in capsys.readouterr().err


def test_cli_garbage_is_exit_2(tmp_path, capsys):
    assert main([_write(tmp_path, "not a diff\n")]) == 2
    assert "does not look like" in capsys.readouterr().err


def test_cli_fail_on(tmp_path, capsys):
    path = _write(tmp_path)
    assert main([path, "--fail-on", "deleted-tests"]) == 1
    assert "deleted-tests" in capsys.readouterr().err
    assert main([path, "--fail-on", "huge-file"]) == 0
    assert main([path, "--fail-on", "any"]) == 1
    assert main([path, "--fail-on", "binary,mode-change"]) == 1


def test_cli_unknown_fail_on_flag(tmp_path, capsys):
    assert main([_write(tmp_path), "--fail-on", "whatever"]) == 2
    assert "unknown --fail-on flag" in capsys.readouterr().err


def test_cli_json_flag(tmp_path, capsys):
    assert main([_write(tmp_path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["files_changed"] == 5


def test_cli_output_file_needs_force_to_overwrite(tmp_path, capsys):
    out = tmp_path / "summary.md"
    assert main([_write(tmp_path), "--markdown", "-o", str(out)]) == 0
    assert "| File |" in out.read_text(encoding="utf-8")
    assert main([_write(tmp_path), "--markdown", "-o", str(out)]) == 2
    assert "--force" in capsys.readouterr().err
    assert main([_write(tmp_path), "--markdown", "-o", str(out), "--force"]) == 0


def test_cli_bad_numbers(tmp_path, capsys):
    path = _write(tmp_path)
    assert main([path, "--top", "-1"]) == 2
    assert main([path, "--huge-threshold", "0"]) == 2
    capsys.readouterr()
