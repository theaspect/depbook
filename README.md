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

3. Optionally, `depbook share work` turns `~/.depbook` into a folder that also keeps the group's facts in one place.

[SKILL.md](https://github.com/theaspect/depbook/blob/main/SKILL.md) has every command, the rules and the settings.

## Update

In the project:

```bash
python .claude/skills/depbook/depbook.py update
```

It takes the latest `main` from GitHub, prints the exact commit and writes the files. Review the diff before you run or
commit the new version.

- `--ref <tag or commit>` takes that version instead.
- `--clone ../depbook` reads a local clone, without the network.
- A fork sets `config update_from=owner/repo`. A private one also needs `GITHUB_TOKEN`.

It overwrites local edits to the copy: change the tool in this repository instead.

## Develop

`python -m unittest`

To release, raise `version` in `pyproject.toml`, commit and push, then push its tag:

```bash
git tag v0.1.1
git push origin v0.1.1
```

GitHub tests it and waits for the owner's approval, then publishes it on PyPI. `python release.py` only builds the wheel.

## License

[Apache-2.0](https://github.com/theaspect/depbook/blob/main/LICENSE)
