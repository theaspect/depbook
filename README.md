# depbook

What you know about each third-party dependency, and what each project decided about it: one small Markdown file per
package, readable in a GitHub diff and cheap for an AI agent to query.

- **Facts** hold no secrets: publisher, license, advisories, what a package pulls in. Projects take them from each other.
- **Decisions** are the approved versions, the reasons and the reminders. They stay in their project.

One Python file (3.11+), no dependencies.

## Set up

Get the `depbook` command with `pip install depbook`, or clone this repository and run `python depbook.py` instead.

1. Install it into each project, with the group whose facts it shares:

   ```bash
   depbook install ../my-project --group personal
   depbook install ../company-app --group work
   ```

   This copies the script, the skill and the license to `.claude/skills/depbook/` and creates `.depbook/`. Commit both
   folders: CI and teammates then need nothing else.

2. List the projects on this machine, in the file `~/.depbook`:

   ```bash
   depbook repos add ../my-project
   depbook repos add ../company-app
   ```

   `sync` in a project then takes newer facts from the others of its group. Facts leave a group only from a project that
   allows it with `config public=true`.

   In a project that already has dependencies, `suggest` shows which of them the others have facts on, and `suggest --copy`
   proposes them with those facts. It also names projects nearby that aren't on the list.

3. Optionally, `depbook share work` turns `~/.depbook` into a folder that also keeps the group's facts in one place.

[SKILL.md](https://github.com/theaspect/depbook/blob/main/SKILL.md) has every command, the rules and the settings.
`depbook help` is the short version.

## Check in CI

The commands exit with 0 for fine, 1 for no and 2 for can't tell, and need only Python:

```bash
python .claude/skills/depbook/depbook.py lint              # offline, also good before each commit
python .claude/skills/depbook/depbook.py audit             # is everything the project uses approved
python .claude/skills/depbook/depbook.py advisories --used # every version in use, with all it brings along
python .claude/skills/depbook/depbook.py advisories --used --since 2026-12-01 # only what was published since
python .claude/skills/depbook/depbook.py advisories --used --open # only what needs an answer, one line if nothing does
```

`stats` sums the project up offline: direct and transitive packages, what isn't approved, open advisories. `stats --all` has a line for
each of your projects.

For a script, every command takes `--output json`.

Run `lint` and `audit` on each pull request. Run `advisories --used` and `stale` on a schedule: a new advisory shouldn't
fail somebody's unrelated change. On GitHub, copy the
[sample workflow](https://github.com/theaspect/depbook/blob/main/SKILL.md#in-github-actions), or ask your agent to set it up.
It does both, and keeps the answers between runs with one action, GitHub's own `actions/cache`. depbook
[checks itself](https://github.com/theaspect/depbook/actions/workflows/dependencies.yml) with the same one.

They read npm, Python, Gradle, GitHub Actions and Dockerfiles, and find copied files and scripts loaded from other sites. A copied file that a
decision pins is asked about too, and `depbook compare npm:lodash web/lodash.js` says whether it is the published one, and of which version.

### Gradle runs code

Only Gradle knows the final versions, so `audit` and `advisories --used` run the project's own `gradlew`. That runs the
plugins, the build files and `buildSrc`, with all the rights of whoever started it. depbook runs it only when:
- every plugin and library the build files name is approved;
- the Gradle distribution has a checksum, and `gradle-wrapper.jar` is the one Gradle published.

It passes on no tokens from the environment and leaves no daemon behind. It can't protect you from code in the project
itself, nor hide files from it, so:
- **Keep tokens out of `~/.gradle/gradle.properties`:** Gradle gives them to every build it runs, with or without depbook.
- **Pull requests from strangers:** use `--no-gradle`, or a job on a throwaway machine, on `pull_request` and never on
  `pull_request_target`, with `permissions: {}`, no secrets, and no cache that other jobs restore.
- **On your own machine:** review a branch before you run `audit` on it, or use `--no-gradle`. Opening it in an IDE runs
  Gradle as well.
- **Better still,** let Gradle check every file it downloads:
  [dependency verification](https://docs.gradle.org/current/userguide/dependency_verification.html).

## Update

In the project:

```bash
python .claude/skills/depbook/depbook.py update
```

It takes the latest `main` from GitHub, prints the exact commit and writes the files. Review the diff before you run or
commit the new version. [CHANGELOG.md](https://github.com/theaspect/depbook/blob/main/CHANGELOG.md) says what changed, and what to look at first.

- `--ref <tag or commit>` takes that version instead.
- `--clone ../depbook` reads a local clone, without the network.
- A fork sets `config update_from=owner/repo`. A private one also needs `GITHUB_TOKEN`.

It overwrites local edits to the copy: change the tool in this repository instead.

## Develop

`python -m unittest` runs the tests in `tests/`, without the network. [.claude/CLAUDE.md](.claude/CLAUDE.md) has the layout
and the rules, for people and agents alike. A project that uses depbook gets none of this, only the script, the skill
and the license.

To release, raise `version` in `pyproject.toml` and `VERSION` in `depbook.py`, write its part of `CHANGELOG.md`, commit and push, then push
its tag:

```bash
git tag v0.1.1
git push origin v0.1.1
```

GitHub tests it and waits for the owner's approval, then publishes it on PyPI. `python release.py` only builds the wheel. Once it is on
PyPI, the release on GitHub gets the same part of the changelog:

```bash
python release.py --notes | gh release create v0.1.1 --verify-tag --title v0.1.1 --notes-file -
```

## License

[Apache-2.0](https://github.com/theaspect/depbook/blob/main/LICENSE)
