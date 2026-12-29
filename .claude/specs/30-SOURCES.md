# Sources

How the services depbook asks behave. Read it before changing a request, and add what a real answer showed.

## Checked against the real service (2026-12-26)

**OSV** (`api.osv.dev`)
- `/v1/query` takes a package with a version, or a `commit`. `/v1/querybatch` takes up to 1000 questions and answers in the
  same order. Long answers come in pages, with `next_page_token`.
- It answers `{}` with status 200 to everything it has nothing on, also to a package or a commit that doesn't exist.
  So an empty answer counts as clean only when the registry has that version (D017).
- CVEs of C and C++ projects are often under commits only: no package name, ranges of type `GIT`, fixes as commits.
- It has no ecosystem for GitHub repositories, but answers for their commits.

**GitHub** (`api.github.com`)
- `/repos/{repo}/commits/refs/tags/{tag}` gives the commit of every tag. The shorter `commits/tags/{tag}` answers 422 for an
  annotated tag, such as whisper.cpp's `v1.9.6`, and works for a lightweight one.
- A repository without published advisories answers its feed with `[]`, so that says nothing about whether it has any.
- People type a feed's package names, ranges and fixes by hand: `llama.cpp` for `ggml-org/llama.cpp`, `All`,
  `2023.09.24 - 2024.07.02`, `< nightly 2023.09.24.003044`, commits, or a range that ends before its fix.
- `/repos/{repo}/compare/{fix}...{ours}` says `ahead` or `identical` when our commit contains the fix, `behind` or `diverged`
  when it doesn't, and answers 404 for a commit it doesn't know. Short commits and tags work. With `per_page=1&page=2` it
  leaves out the changed files: 15 KB for 5046 commits of llama.cpp.
- One advisory can list several packages, such as the project's forks, each with its own range.
- Without a token it allows 60 calls an hour, with a user's 5000. `/rate_limit` says how many are left, and costs none.

**npm** (`registry.npmjs.org`)
- Release dates are only in the full document of a package. vite's is 39 MB.
  `/{name}/{version}` is a few kilobytes, answers 404 for an unknown one, and takes `HEAD`.

**Gradle:** see [10-ARCHITECTURE](10-ARCHITECTURE.md), under `GRADLE_SCRIPT`.

## The code relies on it, not checked again for this file

- **npm:** `_npmUser` is who published a version, `dist.attestations` its provenance.
- **PyPI:** `/pypi/{name}/{version}/json` has the upload times, `/simple/{name}/` the `provenance` of each file and the
  `project-status`.
- **Maven repositories:** a `.pom`'s `Last-Modified` is the day of its release. A mirror may give the day it copied it.
- **services.gradle.org:** publishes the checksum of each version's `gradle-wrapper.jar`.
