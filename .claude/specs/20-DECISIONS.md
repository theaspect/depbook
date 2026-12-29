# Decisions

Newest on top. Each has a *Why*, and names the rejected alternative where there was one.

## D031 — Only the first and the last change are kept (2026-12-30)

`origin added` and `origin updated`, which `lint` demands with `require_origin`.
*Why:* whom to ask about a package isn't who approved it. Rejected: a list of all changes, which git has.

## D030 — Who said yes is recorded, and can be prescribed (2026-12-30)

`approve --by --link`; with `approvers` nobody else's counts. A new approval forgets the old name.
*Why:* in a team not everybody may approve everything, a skill for example. It is a record, not a protection: whoever can write the file
can write the name.

## D029 — What no package manager installs is pinned to a file (2026-12-30)

`pin` keeps a file's digest or a text it must hold. `audit` finds images, minified files, jars and scripts from other sites by
itself, and fails when no approved decision pins them.
*Why:* a changed script on another site runs in every visitor's browser, and `audit` didn't mention it. Rejected: guessing the package from the
file's name, since a wrong guess would look approved.

## D028 — Places are folders and files (2026-12-30)

`limit` and `accept --in` take paths. For Gradle it is the project that resolves the version, elsewhere the file that
declares it. When nobody says where, a limited yes doesn't count.
*Why:* one repository can hold an old application beside new ones. Rejected: a `.depbook` per folder, which would repeat all that they share.

## D027 — `via` may name the parent's version (2026-12-30)

`audit` says when the parent is gone or has another version, and doesn't fail.
*Why:* nobody remembers why an override is there. Rejected: working out whether the parent's range now suffices, which only npm's lock file
would tell.

## D026 — Only what is held on purpose is judged when it comes along (2026-12-30)

With `via` another version than approved fails `audit`; without it it is mentioned. Overrides in `package.json` count as
declared.
*Why:* a floor that slips brings its advisory back unseen. Rejected: judging every package with a decision, as Gradle's plugins bring
older copies of what the project itself uses, tried on a real project.

## D025 — A `*` in `covers` needs an owner before it (2026-12-30)

`npm:@lit/*` and `maven:io.netty:*` can cover a family, `npm:lit-*` can't. An invalid pattern covers nothing.
*Why:* whoever registers a free name would get an approval. Rejected: groups as entries of their own, a second kind of file for the
same thing; taking all of a BOM, since it may name other publishers' packages.

## D024 — The repository a registry names is asked too (2026-12-30)

`advisories --used` looks up the GitHub repository of everything without one in our facts, and reads its feed. When GitHub's
remaining calls don't suffice it asks none of them, and exits with 2.
*Why:* GitHub's own database, which OSV takes from, is months behind the projects' feeds, and what comes along was asked about in OSV
only. Rejected: a list of known repositories, which misses the next one; asking until GitHub refuses, which looks complete
and isn't.

## D023 — A range without a fix isn't over at its end (2026-12-26)

A version above `<= 1.5`, or above a bare `1.5`, is "can't tell" when no fix is named. `< 1.5` still ends there, `= 1.5` is that
version only, and a fix in another line of the advisory counts when it is newer than the end.
*Why:* `<= b7991` in llama.cpp is what somebody tested, and nothing says it was fixed since. next.js writes `15.0.0` for all of
15. Of 655 advisories in 43 repositories, 16 lines are like this, so it stays rare. Rejected: "affected", since many
are fixed; ignoring the other lines, which would leave every later next.js in doubt for good.

## D022 — An `accept` that isn't needed is reported, not removed (2026-12-26)

`check` and `advisories` name it when a source lists the advisory with a fix, and none says that it affects this version.
The exit code stays.
*Why:* a forgotten one hides the advisory if it comes back, say after a downgrade. Rejected: also reporting those no source lists,
since silence may be a gap in the source (D002); those without a fix, since `<= b7991` may only be the last version
somebody tried; removing it, since another version in use may need it, and it was the
user's word.

## D021 — A fix that is a commit is looked for in our history (2026-12-26)

When the range can't tell, and the fix of a `github:` package is a commit, GitHub's comparison says whether our version
contains it. All the commits named must be there. Found means not affected, and the evidence is printed. Anything else
stays "can't tell".
*Why:* llama.cpp names commits, so people compared them by hand. Rejected: "affected" when it isn't there, since a fix can
be applied as another commit; the same for npm, PyPI or Maven, since in a repository of many packages the tag `v1.2.3`
may be another package's; commits found in the description, which also names those that brought the bug.

## D020 — An `accept` can be for some versions only (2026-12-26)

`accept ... --versions` takes ranges, like `approve`. For any other version, or one that can't be compared, the advisory
counts again and the output says why. Without it an `accept` holds for all, as before.
*Why:* "the code isn't in this commit" says nothing about the next one. Rejected: binding each to the version of that day,
since "the server is never built" holds for all, and accepting the same thing at every update teaches people not to read.

## D019 — Git hooks look for private words (2026-12-26)

They check the added lines, file names, messages and addresses of each commit, and all of them again at a push. The list of
words is outside the repository. Without the list they stop everything.
*Why:* what a public repository showed once can't be taken back. Rejected: a check in CI, which comes after the push and
would need the list there; the list in the repository, which would publish it.

## D018 — The skill proposes a weekly check, where "can't tell" only warns (2026-12-26)

The agent offers the workflow to a project that has none. Exit 1 fails it, exit 2 leaves a warning on the run.
*Why:* a project with `actions/checkout` alone gets exit 2 every week, as nobody publishes its advisories, and a run that
is always red is ignored. Rejected: `install` writing the file, since a workflow is the project's to decide.

## D017 — An empty answer is clean only for a version that exists (2026-12-26)

When OSV lists nothing, `advisories` and `check` ask the registry whether it has that version, else exit 2.
`advisories --used` doesn't: those versions come from lock files and Gradle, so somebody has installed them.
*Why:* OSV answers a misspelled name like a clean one. Rejected: asking for each version in use, which is hundreds of
requests for a typo that can't be there.

## D016 — Advisories are checked weekly, not on a push (2026-12-26)

`scheduled.yml` runs `advisories --used` and `stale` on depbook's own tools.
*Why:* it is what the README tells other projects to do. Rejected: a step in `ci.yml`, since a new advisory would fail
somebody's unrelated change.

## D015 — OSV is asked by commit about `github:` packages (2026-12-26)

A tag is looked up on GitHub first. An empty answer is a note, never "clean".
*Why:* a CVE of whisper.cpp was only in OSV, under commits, and its own feed is empty. OSV answers an unknown commit and a
clean one alike. Rejected: only for versions that are commits, since most are pinned by tag.

## D014 — In its own feed, every advisory is about a `github:` package (2026-12-26)

Whatever package it names, or none, it counts. When it lists several, only the lines that name ours or none do.
*Why:* maintainers type the package's name by hand. Of llama.cpp's 13 advisories one names `ggml-org/llama.cpp`, the
others `llama.cpp` or nothing, and they were skipped without a word. Rejected: also accepting the short name only, since
the empty ones would still be missed; counting every line of an advisory that names ours, since the others are forks.

## D013 — A range that ends before its fix is "can't tell" (2026-12-26)

In a project's own feed, a version past the end of the range but older than every fix gives exit 2. A range without an
end, such as `>= 1.0` or "All versions before patch", ends at its fix.
*Why:* llama.cpp's GHSA-96jg-mvhq-q7q7 says `< b7437` and names the fix `b7824`, so b7500 would have passed as clean.
Rejected: trusting the range alone, and calling such a version affected, since the fix may be the wrong one.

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
depbook, which would need Docker everywhere; a Gradle home of its own, to hide the tokens in
`~/.gradle/gradle.properties`, since build code can open that file by its path. Code in the project itself stays the user's risk, and the documents say so.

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
*Why:* plenty of good packages have an install script or no provenance. Rejected: warning about each, which would teach
people to accept without reading.

## D006 — `advisories --used` asks about all that comes along (2026-12-26)

The versions come from the lock files and from Gradle.
*Why:* most of what a project runs is what its packages bring. Rejected: leaving it to Dependabot, which proved
unreliable.

## D005 — Only what is declared needs a decision (2026-12-26)

What comes along is reported only when it is rejected here.
*Why:* nobody reads hundreds of decisions. Rejected: a decision for everything that comes along. Its advisories
are covered by D006.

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

The tool is `depbook.py`, and it imports nothing else.
*Why:* a tool that guards against supply-chain attacks shouldn't bring a supply chain of its own. Rejected: a package of
modules, see D009.
