# diffglean

![Python](https://img.shields.io/badge/python-3.10%2B-blue) ![License](https://img.shields.io/badge/license-MIT-green) ![Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen)

`git diff --stat` tells me how much changed. It does not tell me what to
look at first. I kept opening big diffs and reading them top to bottom,
which means the deleted test file on line 900 gets the same attention as
a typo fix on line 3.

diffglean reads a unified diff and gives me the review summary I
actually want: files grouped into code / tests / docs / config, the
biggest hunks, and a short list of things worth a second look — deleted
tests, brand-new TODO markers, binary files, one file swallowing the
whole change, mode changes hiding in the noise.

## What it looks like

```console
$ git diff main...HEAD | diffglean
5 files changed, +4 / -4 lines.

code (2 file(s), +3 / -0)
  M src/auth.py        +3     -0
  M scripts/deploy.sh  +0     -0

tests (1 file(s), +0 / -4)
  D tests/test_auth.py  +0     -4

docs (1 file(s), +1 / -0)
  M docs/guide.md  +1     -0

other (1 file(s), +0 / -0)
  M assets/logo.png  +0     -0      [binary]

Biggest hunks (top 3)
      4 lines  tests/test_auth.py @@ -1 +0 @@ (+0 / -4)
      3 lines  src/auth.py @@ -10 +10 @@ (+3 / -0)  def login(user):
      1 lines  docs/guide.md @@ -1 +1 @@ (+1 / -0)

Worth a second look
  [new-todo] src/auth.py: 1 new TODO/FIXME marker(s)
  [deleted-tests] tests/test_auth.py: test file deleted
  [binary] assets/logo.png: binary file changed (contents not reviewable)
  [mode-change] scripts/deploy.sh: file mode 100644 -> 100755
```

That output is real — it comes from
[`examples/sample.diff`](examples/sample.diff) in this repo, so you can
run it yourself before trusting me.

## Install

```bash
pip install git+https://github.com/codewithkrrish/diffglean.git
```

Python 3.10+, no dependencies. It reads diff text, so it works with any
tool that produces one — git, `diff -u`, a patch file someone mailed you.

## Usage

```bash
git diff | diffglean                       # summary of unstaged changes
git diff main...HEAD | diffglean           # summary of a branch
diffglean change.patch                     # from a file
diffglean change.patch --markdown          # table for a PR comment
diffglean change.patch --json              # for scripts and dashboards
diffglean change.patch --top 10            # list the 10 biggest hunks
diffglean change.patch --huge-threshold 200
```

### In CI

`--fail-on` turns a flag into a failing check. Exit codes: `0` fine,
`1` a `--fail-on` flag fired, `2` the input was not a readable diff.

```bash
# Block merges that delete tests or sneak in a binary
git diff origin/main...HEAD | diffglean --fail-on deleted-tests,binary

# Or fail on anything flagged at all
git diff origin/main...HEAD | diffglean --fail-on any
```

Flags: `deleted-tests`, `new-todo`, `binary`, `huge-file`,
`mode-change`, and `any`. Repeat the option or comma-separate it.

Writing to a file is explicit about overwriting, because clobbering a
summary someone already pasted somewhere is a bad default:

```bash
diffglean change.patch --markdown -o summary.md          # refuses if it exists
diffglean change.patch --markdown -o summary.md --force  # overwrite on purpose
```

## How it classifies files

Tests win over code (`tests/test_api.py` is a test first), then docs
(`.md`, `.rst`, anything under `docs/`), then config (`.toml`, `.yml`,
`Dockerfile`, lockfiles, …), then code by extension. Anything else is
`other`, which is honest — I would rather say "other" than guess.

An empty diff is a valid answer ("No changes in this diff.", exit 0).
Text that is not a diff at all is an error with exit 2, because a CI
check that silently passes on garbage is worse than no check.

## Limitations

- It summarises the diff you give it; it does not run git for you. That
  is on purpose — piping keeps it usable with patches from anywhere —
  but it means the numbers are only as fresh as your pipe.
- Classification is by path and extension, not by reading the code. A
  `.py` file full of prose still counts as code.
- `new-todo` matches TODO/FIXME/XXX/HACK on added lines, including
  inside strings and comments about TODOs. It is a pointer for a human,
  not a verdict.
- Rename detection relies on git writing `rename from/to` lines (the
  default for `git diff -M`); without them a rename reads as a delete
  plus an add, same as in the diff itself.

## Project structure

```
diffglean/
  parser.py   diff parsing, classification, risk flags
  report.py   terminal / JSON / Markdown rendering
  cli.py      argument handling and exit codes (thin on purpose)
tests/        pytest suite with hand-written diff fixtures
examples/     sample.diff, the one from the output above
```

Run the tests with `python -m pytest tests -q` (33 tests).

## License

MIT — see [LICENSE](LICENSE).

Built by [Krrish](https://github.com/codewithkrrish) ·
Instagram [@espreesio](https://www.instagram.com/espreesio)
