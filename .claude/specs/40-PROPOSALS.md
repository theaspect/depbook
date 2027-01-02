# Proposals

What users of depbook asked for, why, and what became of it. Newest on top. Look here before you propose or build something: it may
have been turned down for a reason that still holds. Write each new one down, in general words: nothing about the project it came from.

**Built** means as asked. **Changed** and **declined** say why. What was built has its reasons in [20-DECISIONS](20-DECISIONS.md).

## After 0.8.0: recording a large project's packages, and two reviews of it (2027-01-01)

| Asked for | Why | Outcome |
| --- | --- | --- |
| `advisories --used` includes copied files | A daily check said "nothing" while a copied script had a new advisory | **Built** (D057) |
| Is a copy the published one? | It took five scripts, and two files named the wrong version | **Built**: `compare`, `pin --compare` (D058) |
| Many decisions in one file, all or nothing | Four to seven commands for each package, and half-made entries | **Built**: `apply`, for new entries (D060) |
| Unanswered advisories in what an entry covers | Two stood open beside a text that said all were answered | **Changed**, see below |
| `lint`: the text disagrees with the header | The same | **Changed**: `show` counts what was accepted. See below |
| Copied files without `.min` in the name | 14 were found by hand | **Built**, as a mention (D059) |
| The same address or content in several places | An address was pinned in two files and used in four | **Built**, as a mention (D059) |
| Facts that tell how one project uses a package | 22 had such words | **Declined**, see below |
| Who added a file, by git | Four origins written by hand were wrong | **Built**: `origin --from-git` (D063) |
| When an advisory was published | A daily report needs it | **Built** |
| The newest version that may be taken | It took a `check` for each | **Built**: `newest` (D062) |
| Accepted advisories in the form of another tool | A gate in CI has a list of its own | **Changed**: `list --accepted`, for any tool (D061) |
| The day a fix can be taken, as the `until` | It was worked out by hand | **Built** |
| `covers=a,b` | It gave an unclear error | **Built** |
| `limit` after `propose` and `approve` without a second yes | A version was approved everywhere for a moment | **Changed**: `propose --in`. A second yes is needed only for more folders than before, on purpose (D047) |
| The hash of a symbolic link itself | git stores the link | **Changed**: `pin` says that it follows the link. A hash of the link wouldn't notice another content |

### Changed: unanswered advisories in what an entry covers

*Asked for:* `advisories <entry>` asks about the entry and all it covers.
*Changed, since* `covers` is a pattern: only what the project uses says which packages and versions it stands for, and for Gradle that means
running it. So it is `advisories --used <entry>`, by the same rules as `--used`, and the plain command points to it. Every run ends with how
many advisories are answered and how many are open.

### Changed: the text disagrees with the header

*Asked for:* `lint` warns about an approved version that the text doesn't name, and about "no approval" in the text of an approved entry.
- Built: `show` counts the accepted ones and those that ended, so nobody writes the number by hand.
- Not built: reading the text. Most texts name no version, and "needs no approval from X" is an ordinary sentence. It would be wrong as often
  as right, like the words of D056.

### Declined: `lint` finds how a project uses a package, in the facts

*Asked for:* a warning on "a copied file", "in the decision" or an account's id. Or `facts` writes the advisories by itself.
*Why:* other projects take the facts.
*Declined, since* it is the list of words that was declined after 0.7.0, for the same reason: `private_words` is there for a project's own list. And
advisories written into the facts would be old the next day, while `advisories` asks for them.

## After 0.7.0: a review of a large project's records (2026-12-30)

| Asked for | Why | Outcome |
| --- | --- | --- |
| JSON for `advisories`, then `check`, `audit`, `stale` | A script read the text with regular expressions, and lost unread files, `[MALWARE]` and second ids | **Built** for every command, as `--output json` instead of `--json` (D049) |
| Every file that uses a package, in one call | Several lock files, and a call for each | **Built**, in the text too (D049) |
| A package from another host as a problem of its own | It is a sign of a changed lock file, and stood beside "can't read it" | **Built**, exit 1, accepted by host (D050) |
| A proposed version beside the approved one | `set versions=` took the approval from the version in use | **Built**: `propose` (D051) |
| An entry that only holds an accepted advisory | It stayed `proposed`, and `stale` asked for an answer already given | **Built**: `accepted-only` (D052) |
| An MCP server or skill that is also a package | Neither its age nor its advisories were known under `mcp:` | **Built**: the fact `package` (D053) |
| A renamed package | Advisories are filed under the new name | **Built**: the fact `renamed_to` (D053) |
| One reason for many advisories, also for a family | About 40 of them had the same reason | **Built** as `accept --also`. An `accept` already counted for all that its entry `covers` |
| `lint` warns about verdicts in facts | See below | **Declined** |
| `lint` warns about `scope = "tool"` on what is committed | `audit` then never says that nothing uses it | **Changed**: `audit` says it, as only that knows where a package is declared |
| `lint` warns about an approval without proof | An entry said "still to add: a link" and was approved | **Changed**: two marks, `TODO` and `FIXME`, are found anywhere. A missing link was already reported where an approver is set |
| `audit` says which version a BOM really gives | A version was approved that two services didn't run | **Changed**, see below |
| Versions that a build plugin takes as a setting | That code runs at build time, and nobody saw it | **Built** as asked: `versions_in` (D054) |
| `check github:x@7.0.1` for the tag `v7.0.1` | No date was found | **Built** |
| Fill in the trust analysis | By hand it is slow and goes wrong | **Built**: `facts` and `list --unreviewed` (D055) |
| Share answers between CI runs, and use an old one when a feed fails | Each run asked every feed | **Changed**, see below |
| Remember that a workflow is planned or declined | The skill offers one each time | **Built**: the setting `ci` |
| Keep the token on a redirect behind a proxy | Renamed repositories were asked without it, and refused | **Built**. The anonymous refusal also stopped the calls that had the token, as `note_limit` can't tell them apart: with the token kept, there is none |

### Declined: `lint` warns about verdicts in facts

*Asked for:* a warning on words such as "accepted for local runs", "approved range" or "already used by the docs build" in `book/`, and on
words listed in the settings.
*Why:* other projects take the facts, and there one project's verdict reads like a fact about the package.
*Declined, since:* a fixed list of words is wrong as often as right: "approved by the Apache board" and "accepted as a CNCF project" are
facts. The list in the settings exists already: `private_words`, regular expressions that `lint` looks for in facts. The skill now says
that a verdict belongs into the decision.

### Changed: an approval without proof

*Asked for:* `lint` warns when the kind of package has a named approver and `link` is missing, and on `TODO` or "still to add" in any
approved entry.
*Why:* an entry was `approved` while its own text said that the link to the written yes was still to come.
- There already: with `approvers` set, `lint` reports an approval without the approver's name and link. Not with `approvers_decide=none`,
  nor for an update that the approver needn't decide on: there a name is enough.
- There already: a line that starts with `TODO:`.
- Built: the marks `TODO` and `FIXME` anywhere in the decision or the facts of an approved package. The skill says to use no others.
- Not built: "still to add" and other phrases. Such a list never ends, and each one more is a false alarm somewhere (D056).

### Changed: the version a BOM gives

*Asked for:* `audit` lists every version in use with its modules, and says without Gradle that a BOM's version wasn't checked.
*Why:* a version was approved for two services that run a lower one, because a third had it.
With Gradle `audit` already judged every version in use, and says "no" with the module. The mistake passes when Gradle isn't run. So:
- Built: when Gradle resolves a library to several versions, all are listed with their modules, and in JSON every one.
- Built: without Gradle the list of such libraries ends with "These were not checked".
- Not built: another exit code for that. `--no-gradle` is chosen on purpose, and every project with a BOM would then fail.

### Built: versions that a build plugin takes as a setting

*Asked for:* a list in the settings of file, pattern and package.
*Why:* `toolVersion = "4.0.1"` of a code generator is no dependency that a reader knows, yet that code runs at build time.
- There already, as a way around: `add` it and `pin` the file with that text, so `audit` fails when the text changes. Its advisories had to be
  asked about by hand, and nobody noticed when the version was never recorded.
- Built: `versions_in`. `audit` judges the version, `advisories --used` asks about it, and an expression that finds nothing is reported.
- Built: `audit` mentions `...Version = "4.0.1"` in Gradle files when no dependency uses it, with exit 0.
- Not built: guessing the package. The name of a setting doesn't tell it, and a wrong guess would look checked (D054).
- Still open: what the tool brings along is seen only when Gradle resolves it.

### Changed: an old answer when a feed fails

*Asked for:* say which folder to cache, its key and how long an answer holds, and use a kept answer, with its age, instead of failing.
*Why:* the check should run in several workflows without asking every feed each time.
- Which folder to keep, its key and how long an answer holds were documented already.
- Built: the date of a Maven release is kept for good. npm's document also holds warnings that change, so it is asked again. A GitHub
  release can be deleted and made again, so its date is asked again too.
- Built: the last answer is shown with its date.
- Not built: exit 0 with an old answer. It can't know of a new advisory, and that is what the run is for (D002). A project that wants it
  has `warn_only=no-answer`.

## After 0.9.0: the whole state at a glance (2027-01-01)

*Asked for:* statistics that show the state of the whole supply chain, offline, with direct and transitive packages apart.
*Why:* `audit`, `advisories --used`, `stale` and `list` each tell a part.
- Built: `stats`, and `stats --all` for every project on the machine (D064).
- Not built: a score, which would be read instead of the numbers.
- Built after a first try on a large project (0.10.1): copied files apart from direct ones, and open advisories by severity. Most were low,
  and one total looked worse than it was. Those without a severity have a line too, or they would seem harmless.

## After 0.10.1: a run with Gradle on a large project (0.11.0, 2027-01-01)

- Built: open advisories at runtime apart from the others (D065), with settings for a project's own configurations, which are "not known".
- Not built: leaving out library modules that nobody deploys. They count too much, and never too little.
- Built: `stats` keeps what Gradle resolved, and judges it. It showed "not approved 0" beside many that it couldn't tell.
- Changed: old versions that only a tool brings were to be no finding in `audit`. They stay one, and it says that they aren't used at
  runtime. To approve one only for the tool's folder there is `limit`.
- Changed after a second run: two configurations of a coverage plugin couldn't be resolved, and made everything "not known" without
  saying why. Asked for was that plugins' libraries stay "not at runtime" then. Instead such common configurations are known, and a gap
  is named. Built: a setting with a comma is refused, and a name that sorts nothing is told.
- Changed in 0.12.0: only a note, and exit 0, for what Gradle can't resolve in a configuration that nobody ships. A person names those
  configurations (D066).

## After 0.11.0: depbook instead of a project's own scripts in CI (0.12.0, 2027-01-02)

- Built (D067): only what is open, a warning before an acceptance ends, and acceptances that nothing needs any more.
- Not built: naming acceptances for packages that are gone altogether.

## After 0.6.0: a reviewed copy that clears a version (2026-12-30)

*Asked for:* when only a project's own feed flags a version, and the copy GitHub reviewed leaves it out, don't count it.
*Why:* the newest release stayed flagged for good when its project named no fix, and each needed an `accept` by hand.
**Changed** (D048): on the feeds of 43 projects the rule as asked also cleared 24 versions that the project itself clearly calls affected. So it
clears nothing there, nor where the project names a later version than the review.

## After 0.5.1: whom to ask about an update (2026-12-30)

*Asked for:* a switch under which the approver decides on new packages only.
*Why:* a named person decides rarely, and updates are many.
**Changed** (D047): four levels instead of a switch, since projects differ on major versions. A wider place goes back to the approver, which
the first draft let anybody approve.

## After 0.5.0: a false "can't tell" for undici (2026-12-30)

*Asked for:* read `7.23.0 < 7.28.0` as a range.
*Why:* 14 advisories were unclear that GitHub's copy shows as harmless.
**Built** (D045). One stayed unclear, as its range and its fixes contradict each other. Then depbook didn't choose (D046), and since 0.7.0
the reviewed copy settles it.

## After 0.3.0: what large projects lacked (0.4.0 and 0.5.0, 2026-12-30)

These were built as decided. What was turned down on the way:

| Idea | Why not |
| --- | --- |
| Approving a group of packages by a free name, `npm:lit-*` | Anybody can publish such a name (D025) |
| Taking all of a BOM as one family | It may name other publishers' packages (D025) |
| Judging every package with a decision when it comes along | Gradle's plugins bring older copies of what the project uses (D026) |
| A `.depbook` for each folder | It would repeat all that they share (D028) |
| Guessing a copied file's package from its name | A wrong guess would look approved (D029) |
| A list of all changes to a package | git has it (D031) |
| Remembering when `advisories` last ran, for what is new | A state per machine, which CI doesn't have (D034) |
| Using Gradle's cache without being told | It holds other projects' versions (D035) |
| Hiding what is below `min_severity` | Nobody would know what the setting hides (D036) |
| Keeping feeds for a day | The release hijacked this morning is what one looks for (D038) |
| Waiting inside the run for GitHub's limit | It costs an hour of the runner (D042) |
| More exit codes | 0, 1 and 2 are an interface (D043) |

## After 0.2.0: tokens that Gradle reads (2026-12-26)

*Asked for:* say that filtering the environment doesn't hide `~/.gradle/gradle.properties`.
*Why:* people keep tokens there, and any build code can read it.
**Built** in the skill and the README. A Gradle home of its own was declined: build code can open the file by its path (D010).
