# Changelog

What a user of depbook notices, newest on top. The reasons are in the
[decisions](https://github.com/theaspect/depbook/blob/main/.claude/specs/20-DECISIONS.md).

## 0.12.0

For scheduled runs in CI.

**New:**
- `advisories --open` prints only what needs an answer, and one line when nothing does.
- `stale` warns 7 days before an acceptance ends, with exit 0. The setting `accept_warn_days` changes that.
- A full `advisories --used` names acceptances that can go, as no source has that advisory for a version in use any more.
- The setting `gradle_gaps` names configurations nobody ships, where a dependency that Gradle can't resolve is a note and not exit 2.

## 0.11.0

After the update run `advisories --used` once, with Gradle where the project has it: `stats` shows the new numbers from then on.

**New:**
- With Gradle, `advisories --used` says whether a library is used at runtime, and `stats` counts open advisories by that. So what ships is apart
  from plugins, compilers and tests. What only a configuration of the project's own has is "perhaps": sort those with the new settings
  `gradle_runtime` and `gradle_build`.
- `audit` adds the same to a finding. It still fails for what isn't used at runtime: build tools run code too.

**Fixed:**
- `stats` said "direct, not approved 0" while it couldn't tell the versions of some. It shows `?` or `3+` then. After a run with Gradle it knows
  them, and judges them by today's decisions.
- Two labels in `stats`. Waiting proposals say from how many days on they count, and versions that the last `advisories --used` couldn't tell
  are no longer called "unread", as files are.

## 0.10.1

- `stats` says how severe the open advisories are, and `stats --all` how many are high or critical. Run `advisories --used` once for it.
- **Fixed:** `stats` counted open advisories on copied files as direct. They have a line of their own.

## 0.10.0

**New:**
- `stats` shows the project in numbers, offline: decisions, direct and transitive packages, what isn't approved, open advisories and what to
  look at. `stats --all` has a line for each project this machine knows. Advisories are as of the last `advisories --used` here.

## 0.9.0

**Look at this before you update:** `advisories --used` now asks about copied files too, and whatever else a decision pins. It said
nothing about them, and exited with 0. So a run may turn red:
- 1 for an advisory on a copy;
- 2 when nothing says which version a file has: `pin ... --version`;
- 2 for a pinned `generic:` or `docker:` package that no source knows: `set ... package=npm:...` when npm has it, else `config warn_only=no-source`.

A copy of depbook before 0.9.0 refuses pins with a version in `lint`, so update it everywhere the project uses it.

**New:**
- `compare` says whether a copied file is the published one, of which version, or what differs. `pin --compare` notes the result.
- `apply` proposes all packages of a file, or none, and prints a table to say yes to.
- `newest` names the newest version that is old enough and has no open advisory.
- `advisories --used <entry>` asks about an entry and all it covers. Every run says how many advisories are answered and how many are open.
- Each advisory shows when it was published, and a fix that is still too new the day it can be taken.
- `list --accepted` lists what was accepted, with the last day it holds. In JSON, another tool's list can be made from it.
- `origin --from-git` says who added a file or last changed it, through renames and copies.
- `audit` mentions scripts and styles that look copied, and files with the same content or address as a pinned one.
- `propose --in` proposes a version for some folders only. `show` counts what was accepted.

**Fixed:**
- `advisories npm:x@1.2` counted what was accepted only in a folder, even when the package is a copied file in that folder.
- `set covers=a,b` takes a list.

## 0.8.0

**Look at this before you update:**
- A lock file that takes a package from another host than its registry now fails `audit` and `advisories --used` with 1. It was "can't
  tell", 2. When the host is right: `accept npm:x foreign:<host> "why"`, or your proxy in `npm_urls`.
- `lint` finds the marks `TODO` and `FIXME` anywhere in an approved entry, not only a `TODO:` at the start of a line.

**New:**
- `--output json` with every command: one object for scripts, with a format number.
- `advisories --used` names the files that use each package it lists.
- `propose` keeps the approved versions in force while another one waits for a yes.
- `accept` on a package without an entry starts one that approves nothing. `--also` takes more advisories with the same reason.
- `facts` writes what the registries and GitHub say about a package: age, releases, maintainers, stars, downloads.
  `list --unreviewed` names the approved packages without such an analysis.
- The facts `package`, for an MCP server or a skill published as a package, and `renamed_to`.
- The setting `versions_in` names versions that a build plugin takes as a setting. `audit` mentions those in Gradle files that nobody has
  named yet. The setting `ci` records that a workflow is planned or declined.
- `audit` lists the modules of a library that Gradle resolves to several versions, and names a `tool` that the project's files declare.
- When a feed doesn't answer, its last answer is shown with its date. The exit code stays 2 or worse.

**Fixed:**
- `check github:actions/checkout@7.0.1` finds the release tagged `v7.0.1`, and the other way round.
- Behind a proxy a redirect within GitHub keeps the token. Without it every renamed repository was asked anonymously, 60 calls an hour, and
  once those were used up depbook stopped asking GitHub at all.

## 0.7.0

- An advisory that a project wrote unclearly no longer counts when the copy that GitHub reviewed has a fix for every range and leaves
  our version out. It is still shown, as `[NOT AFFECTED, by GitHub's review]`. It clears nothing where the project clearly says
  "affected".

## 0.6.0

**Look at this before you update:** with `approvers` set, the approver now decides on new packages only. For every version, as before:
`config approvers_decide=all`.

- `approvers_decide`: `none`, `new` packages, also new `major` versions, or `all`.
- The approver's last yes stays in the decision, and anything wider than it goes back to the approver.
- `limit` with other folders makes a decision `proposed` again.

## 0.5.1

- `7.0.0 < 7.28.0` in an advisory is read as a range. undici, Next.js and SvelteKit write it so, and each was a needless "can't tell".
- The skill says what to do when an advisory's range and its fixes contradict each other.

## 0.5.0

- Ranges that people write by hand are read as alternatives, and the fix of its own line counts for a version. A review on real
  advisories closed several ways to a wrong "clean".
- `advisories --since`, `--in`, `--from` and `--gradle-cache`.
- Answers are kept on the machine, so later runs are faster and hardly use GitHub's limit. When the limit is too low, a run reads what
  it can, and the next one goes on from there.
- GitHub Actions are looked up in OSV's own list, so "none" is clean for them.
- `private` packages are named to nobody. `min_severity`, and `warn_only` for what only warns.
- `DEPBOOK_PARALLEL` and `DEPBOOK_CACHE_MINUTES`.
- The skill has a complete workflow for GitHub Actions, which depbook runs on itself.

## 0.4.0

- `advisories --used` also reads the feeds of what comes along.
- `covers`: one decision for a family of packages. `via`: who brings a package that is held at a version.
- `limit` and `accept --in`: another answer in some folders or files.
- `pin` ties a decision to a file. `audit` finds Docker images, copied files and scripts loaded from other sites.
- `approve --by --link` and `approvers`: who said yes, and who has to. `origin`: who brought a package in.

## 0.3.0

- `accept --versions`: for any other version the advisory counts again. An `accept` that isn't needed any more is named.
- A fix that is a commit is looked for in the history of a `github:` package.
- `<= 1.5` without a fix is "can't tell" above its end, not clean.

## 0.2.2

- A version is clean only when its registry has it: OSV says "none" about a misspelled name too.
- Advisories in a repository's own feed count whatever name they give the package, and OSV is asked about `github:` packages by commit.
  They were skipped without a word. (This was 0.2.1, which was never published.)

## 0.2.0

- `audit` and `lint` check a whole project, `advisories --used` every version in use, and Gradle is asked for the versions only it knows.
- `check` warns about signs of a hijacked release. `suggest` finds facts in other projects.
- Without a command depbook exits with 2, and `--version` tells which copy it is.

## 0.1.0

- The first release: facts and decisions, one file per package.
