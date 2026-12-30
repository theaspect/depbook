# depbook - Development Guide

## What This Is

A command-line tool that keeps what is known about each third-party dependency, and what each project decided about it,
in one small Markdown file per package. [README](../README.md) is for its users, [SKILL.md](../SKILL.md) for the agent
that runs it in a project.

**Stack**: Python 3.11+, standard library only. Windows and Linux.

## One File Ships

A project gets three files, `depbook.py`, `SKILL.md` and `LICENSE` (`TOOL` in the script), and **the script is one
file**. Everything else here, such as tests, specs and CI, is for development and must never be needed there.

- Never split `depbook.py`, nor make it import anything outside the standard library: `tests/test_one_file.py` fails.
- `depbook.py`, `SKILL.md` and `LICENSE` stay in the root: `update` in installed copies reads them there.
- `update` in an old copy fetches only the files that copy knows, so a new file in `TOOL` arrives one update late.

## Layout

| Path | Holds |
| --- | --- |
| `depbook.py` | The tool, in sections marked `# ---` |
| `SKILL.md` | Every command, option and setting. A test fails when one is missing |
| `CHANGELOG.md` | What users notice in each version. GitHub's releases take their text from it |
| `release.py` | Builds the wheel and publishes it; also pip's build backend |
| `scripts/` | The check for private words, and the git hooks that run it |
| `tests/` | One file per topic. `support.py` has the made-up project and the canned answers |
| `requirements-dev.txt` | The linters, pinned by hash |
| `.depbook/` | depbook's own book, for its development tools |
| `.claude/specs/` | [How it works and why](specs/CONTENTS.md) |

## Commands

```bash
python -m unittest                    # all tests, no network
python -m unittest tests.test_check   # one topic
python depbook.py lint                # this repository's own book
python depbook.py audit
python release.py                     # only builds dist/*.whl

git config core.hooksPath scripts/hooks  # once per clone, see Rules
python -m venv .venv                  # once; then the tools, pinned by hash
.venv/Scripts/python -m pip install --require-hashes --no-deps --only-binary :all: -r requirements-dev.txt
.venv/Scripts/ruff check && .venv/Scripts/ruff format --check
.venv/Scripts/ty check depbook.py release.py scripts/privacy_scan.py
.venv/Scripts/python -m coverage run -m unittest && .venv/Scripts/python -m coverage report
```

On Linux it is `.venv/bin`. Run all of these before saying that a change is done, as CI does, and with these pinned tools:
another version of ruff formats differently.

## Rules

- **A behaviour change comes with** its test, its line in `SKILL.md`, and in `README.md` if a user would notice.
- **Never clean by accident.** What a source, a file or Gradle didn't answer is `UNSURE` (exit 2), never `OK`. Exit
  codes are an interface: 0 fine, 1 no, 2 can't tell.
- **Installed copies must keep working** on the files they already have. Don't rename a field, a setting or a command
  without reading the old name too.
- **Tests touch no network** and run no Gradle. After changing `GRADLE_SCRIPT` or `run_gradle`, also run `audit` on a
  copy of a real Gradle project: mocks can't show that Gradle refuses the script. After changing a request to OSV, GitHub
  or a registry, run `advisories` or `check` on a real package: canned answers repeat what we believe about the service.
  What it showed goes to [30-SOURCES](specs/30-SOURCES.md).
- **This repository is public.** No names of private projects, people, tickets or paths of this machine, in code, tests,
  specs or `.depbook/`. The hooks look for them before each commit and push, by a list outside the repository
  (`scripts/privacy_scan.py`). A hit is a leak until judged: fix it, or ask the user whether it is harmless. Never
  `--no-verify`, and never write the found word into the repository.
- **Never guess at an unclear or incomplete spec:** stop, ask with a concrete example, update the spec, then build. A guess
  builds the wrong thing, and the next session needs the answer too.
- **Log a decision** in [20-DECISIONS](specs/20-DECISIONS.md), with its *Why* and the rejected alternative.
- **A proposal from a user or another session** is written down in [40-PROPOSALS](specs/40-PROPOSALS.md): what was asked, why, and
  why it was built, changed or declined. In general words, nothing about the project it came from.
- Style: flat code, guard clauses, comments that say why. Every function outside `tests/` has type annotations.

## Dependencies

The tool has none, and stays that way. Development tools and GitHub Actions need the user's yes first, recorded in
`.depbook/` with the tool itself: `python depbook.py add`, then `check`, then `approve` on their word. A *proposed*
package is not approved: don't install it.

## Releases

Raise `version` in `pyproject.toml` and `VERSION` in `depbook.py`, which a test compares, and write its part of
`CHANGELOG.md`, first what may break. The user commits, pushes and tags ([README](../README.md#develop)). A tag publishes to PyPI after their approval on GitHub. PyPI never takes the same
version twice. Then the release on GitHub, as the README says.

## Deliberate Differences

- **The settings are described in `SKILL.md`, not in `docs/`:** a project gets only the skill, and the agent there needs
  them. A second table would drift apart.
