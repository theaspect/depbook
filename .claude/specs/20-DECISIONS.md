# Decisions

Newest on top. Each has a *Why*, and names the rejected alternative where there was one.

## D067 — A scheduled run says only what to do, and what it didn't look at (2027-01-02)

`--open` leaves out what is answered. Its last line counts versions, private packages and accepted gaps, so that "nothing open" can't hide them.
Packages without a source are only a number too once `warn_only` names `no-source`. Any other kind is printed even then.
Acceptances that end soon, or that nothing needs, are told and never change the exit code. The second kind only after a full run without gaps.
*Why:* a project kept a script of its own for these, as the full text had thousands of lines. Rejected: leaving the answered ones out of the
JSON, which scripts read already; exit 1 for what ends soon, which fails everybody's build a week early; naming acceptances for packages that
are gone, since a tool that no file names looks the same.

## D066 — A person names the gaps that are fine (2027-01-02)

`gradle_gaps` takes configurations. What Gradle can't resolve there is a note. It is refused for what gets into the product, and waits while
nobody has sorted that configuration.
*Why:* a coverage plugin has gaps that can't be repaired, so a run with Gradle never ended with 0. Rejected: doing it for every configuration
known not to ship, since that version went unchecked and a build tool runs code too; `warn_only=unread`, which also lets through a run where
Gradle failed.

## D065 — What ships is what Gradle has on a runtime classpath, or what a person says (2027-01-02)

Every `...untimeClasspath` of a project counts, but those of tests and `buildSrc`. When one of them has gaps, or a build has none, a library
that isn't there is "not known" and never "not at runtime". So is one in a configuration that is neither Gradle's nor Kotlin's own, until
`gradle_runtime` or `gradle_build` names that. The exit codes don't change with it. Distinct names of common plugins (kapt, Kover,
`developmentOnly`) are known as build-only. Names a project could use for something else (`console`, `shadow`) are not.
*Why:* in a large project most open advisories came from plugins, generators and tests, and somebody sorted them by hand. An application
server reached the image through a configuration of its own, and would have been "not at runtime". Rejected: guessing by such a
configuration's name; counting only modules that build something runnable, since one deployed in another way would be hidden; leaving out what
isn't at runtime, since a build tool runs code next to the credentials; `dev` in npm's lock file, since bundled pages often have all their
packages there; letting a gap leave alone what only plugins have, since the part that is missing could bring the same library: the output
names the configuration with the gap instead.

## D064 — `stats` is offline, and never judges (2027-01-01)

It counts from the files, exits with 0, and says "unknown" where no lock file tells what comes along. `advisories --used` over the whole
project keeps its totals in the machine's cache, and `stats` shows them with their day, also for what only Gradle knows.
*Why:* the state was spread over four commands, two of them slow. Rejected: an option to ask Gradle or the sources, since `audit` and
`advisories` do that; keeping the totals in `.depbook/`, since each run would change a committed file. D034 declined to remember the last run
because a verdict would then depend on the machine: here none does.

## D063 — git says who and when, a person says why (2027-01-01)

`origin --from-git` prints the commits that added, moved, copied and changed a file, and a command to complete. It writes nothing.
*Why:* origins written by hand named later commits that only moved the file. Rejected: writing it, since the reason isn't in git, and a clone
with few commits names the wrong person.

## D062 — `newest` looks for a version, and approves none (2027-01-01)

From the highest version down, it takes the first that is old enough and has no advisory that counts. It leaves out pre-releases, withdrawn
versions and those above npm's `latest`, and keeps to a variant such as `-android`. When a source doesn't answer it stops.
*Why:* finding it took a `check` for each version. Rejected: going on to an older version when a source fails, which would name a worse one
without saying so.

## D061 — The end of an acceptance is told as its last day (2027-01-01)

`list --accepted` gives `until`, from when it counts again, and `last_day`, the day before.
*Why:* other tools hold an exception on its end date as well, so the same date would mean another day. Rejected: writing the list of one such
tool, since npm's own `audit` has none and each gate has its own form.

## D060 — `apply` is all or nothing, and approves nothing (2027-01-01)

It checks every package before it writes, starts new entries only, and restores the files when a write fails.
*Why:* scripts that ran many commands left half-made entries. Rejected: changing existing entries with it, since a mistake in the file could take
back an approval; approving in the same file, since the yes comes after somebody has read the table.

## D059 — What only a person can tell is mentioned (2027-01-01)

`audit` names files that look copied and files with a content or an address pinned elsewhere, with exit 0. Copies with `.min` in the name still
fail, as before. *Why:* a list by names missed 14 copies in a large project. Rejected: failing for them, since a project's own files have such first
lines too.

## D058 — A copy is compared in memory (2027-01-01)

`compare` fetches the archive from the registry, checks its checksum, and reads it without writing or running anything. More than 300 MB
unpacked is refused. The same but for line ends, spaces at the ends of lines, a byte order mark and the source map comment counts as the same.
Without a version it tries at most 40, starting at the one the file names.
*Why:* the version in a file's first lines was wrong in two of the copies that were looked at. Rejected: ignoring all white space, since inside a
string or in Python it means something; a service that lists the hashes of npm's files, since it would be one more to trust.

## D057 — What is pinned is in use (2027-01-01)

`advisories --used` asks about the version of each pinned file. It is the pin's own, the one in its text, or the decision's only exact version, else
"can't tell". A package without any source is "can't tell" too, by the user's choice, and `warn_only=no-source` makes it a warning.
*Why:* a copied library with known holes got "0 versions in use" and exit 0. Rejected: naming the unknown ones with exit 0, which is clean by
accident; asking about every entry of the book, since most of it isn't in use as a file.

## D056 — What is still open has one of two marks (2026-12-30)

`TODO` or `FIXME`, in capitals. `lint` finds them anywhere in an approved entry, and the skill tells the agent to use no other words.
*Why:* an entry was approved while its text said "still to add: a link". Rejected: looking for such phrases, since the list never ends and
ordinary text would match.

## D055 — `facts` writes numbers, and no words of others (2026-12-30)

It collects dates, counts and a license's name from the registries and GitHub, under a heading of its own that the next run replaces. It sets
neither `checked` nor `license`.
*Why:* gathering them by hand is slow, and a description or a maintainer's name could hold an instruction for the agent that reads the file.
`checked` means that somebody looked, and the license is read in its file. Rejected: a score of trust, which would be read instead of the facts.

## D054 — The project says where else a version is written (2026-12-30)

`versions_in` names a package, files and an expression. An expression that finds nothing is reported.
*Why:* a code generator's version is a setting of its plugin, and its code runs at build time. `audit` mentions
`...Version = "4.0.1"` in a Gradle file when nothing accounts for it, or nobody would think of it. Rejected: guessing the package from the
setting's name, since a wrong guess would look checked; failing for it, since some of them name no package at all.

## D053 — A fact says under which other name to ask (2026-12-30)

`package` for an MCP server or a skill that is published as one, `renamed_to` for a package with a new name. The decision, with its approver,
stays under its own name. For a new name both are asked.
*Why:* advisories are filed under a name nobody asked about, which looked like "none". Rejected: following GitHub's redirect of the
repository, which says nothing about the package's name.

## D052 — An entry may hold only what was accepted (2026-12-30)

`accept` on a package nobody decided on starts an entry with the status `accepted-only`. It approves nothing, and `add` turns it into a
proposal. A package that a family covers keeps the family's entry.
*Why:* what comes along needs no approval (D005), but its advisory may need an answer, and a `proposed` entry kept asking for one.

## D051 — A proposal waits beside what is approved (2026-12-30)

`propose` keeps it as `pending` in the same decision. `approve` adds its versions, `reject` drops only them.
*Why:* `set versions=` took the approval from the version in use for as long as the update waited. Rejected: a second file, since every
lookup would have to know of both.

## D050 — A package from another host is a "no" (2026-12-30)

`foreign` is a problem of its own, exit 1, in `audit` and `advisories --used`. It is accepted for a host: `foreign:evil.example`.
*Why:* a changed address is how a lock file is tampered with, and it stood among the files that couldn't be read. Rejected: an `accept` for any
host, since the next change would pass with it.

## D049 — Every command speaks JSON (2026-12-30)

`--output json`, before or after the command, as the AWS command line has it. The text is made as before and goes along as `messages`. A
number, `format`, changes when a script would misread the new output.
*Why:* scripts read the text with regular expressions and dropped what they didn't know, such as an unread file. Rejected: `--json` for a few
commands, which leaves the others to regular expressions; several objects, one a line, since half of them would look complete.

## D048 — GitHub's review settles what a project wrote unclearly (2026-12-30)

When only the project's feed has an advisory, and OSV's copy of it was reviewed by GitHub, names a fix for each range and leaves our version
out, it doesn't count. It is still shown. Not when the project itself is clear: it names a later fix or end on our line, a range with a start
and an end that we are in, or a later version the review doesn't know. This changes D046 for such cases.
*Why:* the newest release of a package stayed flagged for good, when its project named no fix, and each needed an `accept` by hand. The risk
is a wrong review of an unclear advisory. Rejected: the review always wins, since on the feeds of 43 projects it would also have cleared
versions that the project says are affected (directus 11.14.2: `<= 11.15.0`, by the review fixed in 11.14.1); the newer copy wins,
since a project's edit may touch something else.

## D047 — The project says what the approver is asked about (2026-12-30)

`approvers_decide`: `none`, `new` packages, also new `major` versions, or `all`. The approver's yes is kept in the decision as `first`, with
its versions, `covers` and folders. An update needs only a name, and anything wider than that yes goes back to the approver.
`limit` with other folders than before makes a decision `proposed` again, with or without approvers: it kept the name of who had approved less.
*Why:* whether to trust a package at all is a rare question for one person, and its updates are many. The default is `new`, by the user's
choice, so a project that has `approvers` asks less after this update: `all` is what it did before. Rejected: a switch for new packages only,
since projects differ on major versions; the first yes from git's history, which the file alone doesn't show.

## D046 — When a clear range and the fixes disagree, depbook doesn't choose (2026-12-30)

`7.23.0 < 7.28.0; < 8.2.0`, fixed in `7.28.0; 8.2.0`, holds for 7.30.5, which is newer than the fix for its major version. That stays
"can't tell" (D044), and the skill says how to settle it: with GitHub's reviewed copy, then an `accept`.
*Why:* here the project forgot `>= 8.0.0`, but `< 3.0.0`, fixed in `2.5.1; 3.0.0`, may also mean that 2.9 never got the fix.
Rejected: "affected", since the range says so, which was a false alarm here; "not affected", since the fix says so, which hides
a hole in the other case.

## D045 — A version before `<` is where the range starts (2026-12-30)

`7.0.0 < 7.28.0` in an advisory means from 7.0.0 up to 7.28.0. When the first isn't below the second it stays "can't tell".
*Why:* undici, Next.js and SvelteKit write it so, and 7.30.5 of undici got 13 needless "can't tell". On the feeds of 43 projects no answer
went from affected to clean. Rejected: reading it only for versions of one line, `10 <10.2.1`, as before.

## D044 — What a review of 0.4 and 0.5 changed (2026-12-30)

A comparison with 1856 real advisories showed versions called clean that were not:
- **A range has one bound in each direction.** `< 1.2.4, < 2.0.5` is two ranges, and `= 1.5` always one of its own. Read as one, they hold for no version.
- **Only a fix that can be compared is a fix.** `n/a`, `none yet` and `master` leave a version above `<= 1.5` in doubt (D023).
- **A fix on our line proves nothing when it is older than the range,** and one that only shares the major version is "can't tell". This
  changes D033.
- **A feed's names are compared as the registry compares them:** `Products.CMFPlone` is `products-cmfplone`.
- **The version in a comment is checked against the commit** beside it. When they differ the commit is what counts.
- **`io.github.*`, `ghcr.io/*` and the like have no owner** for a `covers` pattern (D025).
- **A list given with `--from` proves no installation,** so names in it are looked up in the registry (D017).
- **Text of others is printed as one harmless line,** since the log of GitHub Actions obeys `::` and `##[`.
*Why:* each was a wrong "fine", or a way to one. Rejected: "affected" where the text is unclear, which would be wrong as often.

## D043 — The project says what only warns (2026-12-30)

`warn_only` lists kinds of problems for which `advisories` and `stale` print a warning and exit with 0. By default none. `check` doesn't read
it. This replaces the shell code of D018, which let every exit 2 pass.
*Why:* "no source" is permanent and "a hijacked action without a range" is urgent, and both were exit 2. Rejected: more exit
codes, since 0, 1 and 2 are an interface; an option in the workflow, since a run by hand should say the same.

## D042 — What fits into GitHub's limit is read and kept (2026-12-30)

When it is too low, `advisories --used` reads as many feeds as it can, leaves some calls for the packages it knows by name, says
how many are unread, and exits with 2. The workflow saves the cache also after a failure. This changes D024, which read none.
*Why:* nothing read means nothing kept, so a large project never got through in Actions. Rejected: waiting an hour inside the
run, which costs runner minutes.

## D041 — Actions are asked about by name, and compared here (2026-12-30)

`github:` packages are also looked up in OSV's `GitHub Actions`, without the version. An empty answer is clean when the commit has an
`action.yml` in its root. A moving tag such as `v4` is judged by the first and last version it may stand for.
*Why:* every action was "can't tell", so a weekly run always warned and nobody would have seen a real one. Rejected: asking with the version,
as for npm, since OSV answers nothing for a hijacked one; an empty answer as clean for every repository, since nobody
reviews llama.cpp there; accepting the warning for each action, which would hide the next one.

## D040 — Speed is set by environment variables (2026-12-30)

`DEPBOOK_PARALLEL` and `DEPBOOK_CACHE_MINUTES`, beside `DEPBOOK_CACHE`. A value that can't be used stops the command.
*Why:* what suits a runner doesn't suit a laptop or a slow mirror. Rejected: settings in `config.toml`, which is the
same on all machines; no upper limit, since GitHub refuses more than 100 questions at a time.

## D039 — depbook runs the workflow it recommends (2026-12-30)

The sample in `SKILL.md` checks each change, and twice a week what is new, with the answers kept by `actions/cache`.
`dependencies.yml` is the same but for the script's path and the cache's commit. A test compares them. It replaces `scheduled.yml`
of D016.
*Why:* a sample nobody runs goes wrong unseen. depbook's three packages don't need the cache, the sample does. It is only in the
job that can write nothing, never in `publish.yml`. Rejected: once a week, as GitHub deletes a cache unused for 7 days; `actions/checkout` in it, which each project would have to approve first;
a second copy in the README, which would drift.

## D038 — Answers are kept on the machine (2026-12-30)

A feed is kept with its ETag. Within an hour it isn't asked about again; later GitHub answers 304 when nothing changed. Which repository a
published version names is kept for good. An error is never hidden by what was kept.
*Why:* a project with over a thousand versions needs ~1k of the 5,000 calls GitHub allows an hour, so a few runs used them up. A repeat
takes a small part of that.
Rejected: GraphQL, which has GitHub's reviewed advisories but not a repository's own; GitHub's whole database once a day, as it lacks those
too; keeping feeds for a day, since the hijacked release found this morning is what one looks for; the project's folder, since the answers
are the same for all projects and don't belong in git.

## D037 — Private packages are named to nobody (2026-12-30)

The setting `private` takes patterns, as `covers` does. A pattern that can't be read stops every command that reads the settings.
*Why:* a question to a registry gives away the names of a company's own packages, and somebody could publish one under that name.
Rejected: ignoring a bad pattern, which would send what it was meant to hide; leaving them out by the project's group, which
build files don't always say.

## D036 — `min_severity` shows what it doesn't count (2026-12-30)

Every source must call the advisory less severe; an unknown severity counts.
*Why:* a check that fails on each low one is ignored, and `npm audit --audit-level` is used the same way. Rejected: leaving them out, since
nobody would know what the setting hides.

## D035 — Gradle's cache can stand in for Gradle (2026-12-30)

`advisories --gradle-cache` asks about all that Gradle has downloaded here, and `--from` about a list made elsewhere.
*Why:* until every plugin is approved Gradle isn't run (D004), and then nobody asked about what its libraries bring. Rejected: using
the cache without being told, since it holds other projects' versions and would report what this one doesn't use.

## D034 — News is a filter by date (2026-12-30)

`--since` keeps the advisories that any source published from that day on, and those without a date.
*Why:* a daily look needs only what is new. Rejected: remembering the last run, a state per machine that CI doesn't have; reading GitHub's
whole database for the window, since OSV has the same, malicious releases included, and answers by version.

## D033 — A fix on our own line settles it (2026-12-30)

A version inside a range isn't affected when it has the advisory's fix for its own line, such as 4.1. Of several fixes for one range,
those for its major version will do. Below that fix nothing changes.
*Why:* Netty writes `<= 4.2.15, fixed in 4.2.16` beside `>= 4.1.132, fixed in 4.1.136`, and 4.1.142 lies in the first. Rejected: for a
fix in another range of the same major, since that range may be a different hole.

## D032 — An advisory's range may be several (2026-12-30)

`||`, spans such as `2.19.0 - 2.21.0`, and a comma after which the bounds start again (`< 5.2.9, >= 6.0.0 < 6.2.8`) are read as
alternatives. Approvals don't get this.
*Why:* ws writes its ranges so, and read as one range they hold for no version: each of its advisories looked harmless. Rejected: the
same for approvals, where `<1, >=2` is a mistake and would approve nearly everything.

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
