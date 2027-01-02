# Architecture

## What is stored

| Path | Holds | Leaves the project |
| --- | --- | --- |
| `.depbook/book/<ecosystem>/<package>.md` | Facts | Yes: other projects take them |
| `.depbook/decisions/<ecosystem>/<package>.md` | Decisions | Never |
| `.depbook/config.toml` | Settings that differ from `CONFIG` | No |
| `.depbook/sync.json` | A digest of each entry at its last sync, to tell which side changed since | No |
| `%LOCALAPPDATA%/depbook` or `~/.cache/depbook` | What feeds and registries answered, public data, and the totals of each project's last `advisories --used`. Can be deleted | Not in any repository |
| `~/.depbook` | A file: the projects to read. Or a folder: the same, plus facts shared by a group | Not in any repository |

An entry is a TOML header between two `+++` lines, then free text. Commands change the header, people the text. A key is
`<ecosystem>/<name>`, and each of its parts is a folder or file name, so `parse_package` refuses anything that could
leave the book.

## The script's sections

1. **Packages and files:** names, TOML, entries.
2. **Projects, and where facts come from:** the settings, groups, and which projects may be read.
3. **Decisions:** families (`covers`) and places.
4. **Versions:** ranges in Maven's, npm's and pip's notation. Every comparison answers yes, no or can't tell.
   Tags that count builds (`b7824`) compare with tags of the same letters only.
5. **Advisories:** OSV and GitHub feeds, each answer kept apart, and the search for a package's repository.
6. **The release:** its age and the warnings, then the list of versions and `newest`.
7. **Copies:** archives read in memory, for `compare`.
8. **What the project uses:** `READERS` maps file names to readers, and `Usage` collects what they find. `pinned_releases` adds what the
   decisions pin.
9. **Statistics:** `survey` counts one project from its files and the kept totals.
10. **Commands**, with `apply` after those on facts, then the command line.

## How `audit` finds the versions

1. The readers take what is declared from the manifests, and versions from the lock files. A declared package gets its
   version from the nearest lock file at its folder or above. When that file has several, those in the declared range.
2. If the build files name only approved plugins and libraries, and the wrapper can be trusted, `run_gradle` runs the
   project's wrapper with `GRADLE_SCRIPT`. What it says replaces Gradle's lock files, since Gradle has read those itself.
3. `judge` compares each declared version with its decision, in each place that uses it. What comes along is only searched
   for rejected packages and for those held with `via`.
4. `judge_pins` compares pinned files with what was approved, and looks for a pin on what pages load and what was copied.

`decided_in` finds the entry that speaks for a package, its own or a family's: never look one up by its key alone.

`GRADLE_SCRIPT` is an init script in a temporary folder:
- It asks for `resolutionResult`, so Gradle fetches metadata and not the libraries. Plugins it fetches and runs.
- It goes through `allprojects { }`. A plain loop fails: Gradle lets a configuration be resolved only under its
  project's lock.
- It hooks `projectsEvaluated`, which also fires for `buildSrc` and included builds.
- It names the configuration of each library, and says `classpath` for each `...untimeClasspath`, also when that is empty. `ships` sorts them.
- It writes to a file. The Gradle daemon can outlive the call and would keep a pipe open.

## Limits

- `pnpm-lock.yaml` and workflows are read line by line, since Python has no YAML reader.
- Gradle build files are read with regular expressions. A version put together in code can't be read, and is reported.
- **What is slow** is the network; the script itself takes 0.4 s (measured 2026-12-26, one run each):
  - `check npm:vite` 33 s: release dates are only in npm's full document, 39 MB for vite. A small package takes 3 s.
  - `check pypi:ruff` 9 s: the sources are asked one after another. `advisories --used` asks 16 at a time.
- **Connections stay open,** one per thread and host (`ask`). 105 questions to npm took 3 to 4 s this way and 7 to 8 s with a new
  connection each (2026-12-30, 16 at a time).
- Pages and Dockerfiles are read with regular expressions. An address put together in code isn't seen.
- `advisories --used` is about 40% faster with 16 questions at a time than with 8 (2026-12-30, over a thousand npm
  versions, one run each).
- Maven repositories say nothing about publishers, install scripts or withdrawn versions.
