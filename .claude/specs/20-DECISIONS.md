# Decisions

Newest on top. Each has a *Why* that names the rejected alternative.

## D012 — ruff, ty and coverage for development (2026-12-26)

Pinned by hash in `requirements-dev.txt`, approved in `.depbook/`, and run by CI in a job of their own.
*Why:* they catch what tests don't. The job that publishes never installs them, so none of their code runs next to the
right to publish.

## D011 — `suggest` copies facts, never decisions (2026-12-26)

It finds what a project uses without a decision and offers the facts of others, as a proposal.
*Why:* `sync` serves only packages that already have an entry, so an analysis made elsewhere stayed unseen. Rejected:
also showing what others decided, since decisions hold private reasons and an approval counts only where it was given;
watching the projects it finds nearby by itself, since the list is the user's.

## D010 — Gradle runs with the least it needs (2026-12-26)

Before a run: a distribution checksum, and a wrapper jar that matches Gradle's published one. During it: an allowlist of
environment variables, no daemon, strict dependency verification.
*Why:* approving plugins (D004) says nothing about the wrapper, which runs first and is binary, nor about what a plugin
could steal. Rejected: a list of variables to hide, since nobody knows every secret's name; a container started by
depbook, which would need Docker everywhere. Code in the project itself stays the user's risk, and the documents say so.

## D009 — The repository has tests, specs and CI, a project gets one script (2026-12-26)

Tests are split by topic in `tests/`, and `.claude/` holds the guide and the specs. Projects still get only
`depbook.py`, `SKILL.md` and `LICENSE`.
*Why:* one script is easy to review before it runs, and to copy. Rejected: a package of modules bundled into one file,
since `update` reads the files as they are on GitHub, and a generated file would have to be committed and reviewed too.

## D008 — A warning is accepted like an advisory (2026-12-26)

`accept npm:x publisher "why"` uses the same table as advisories.
*Why:* it has a reason and an end date already. Rejected: a table of its own.

## D007 — Warnings compare a release with the one before it (2026-12-26)

An install script, a publisher or missing provenance counts only when it is new.
*Why:* plenty of good packages have an install script or no provenance. Warning about each would teach people to accept
without reading.

## D006 — `advisories --used` asks about all that comes along (2026-12-26)

*Why:* Dependabot alone proved unreliable, and most of what a project runs is what its packages bring.

## D005 — Only what is declared needs a decision (2026-12-26)

What comes along is reported only when it is rejected here.
*Why:* hundreds of decisions nobody reads are worth nothing. Its advisories are covered by D006.

## D004 — Gradle runs only when its plugins are approved (2026-12-26)

`audit` reads the build files first, and stops when they name something unapproved or unreadable. `--run-gradle` overrides
it.
*Why:* running Gradle runs its plugins, so the check could itself start a malicious one.

## D003 — Ask Gradle for its versions (2026-12-26)

An init script given from outside prints what each configuration resolves to. The result is never stored.
*Why:* build files don't show versions from a BOM, those a conflict raised, or what comes along. Rejected: reading files
only; a committed snapshot, which goes stale; a Gradle plugin, which would be one more dependency.

## D002 — What can't be told is never clean (2026-12-26)

A source that fails, a file that can't be read or an unknown version gives exit 2.
*Why:* silence would look like a clean answer.

## D001 — One file, standard library only (2026-12-26)

*Why:* a tool that guards against supply-chain attacks shouldn't bring a supply chain of its own.
