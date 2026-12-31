# Sources

How the services depbook asks behave. Read it before changing a request, and add what a real answer showed.

## Checked against the real service (2026-12-26)

**OSV** (`api.osv.dev`)
- `/v1/vulns/{GHSA id}` gives one advisory, or 404 when GitHub hasn't reviewed it. `database_specific.github_reviewed` says so, and its ranges
  are clean where the project's are not. It can be older than the project's text: on 2026-12-30 directus GHSA-jr94-gj3h-c8rf was fixed in 11.14.1
  there, and in 11.15.0 by the project. It has no `ETag`.
- `/v1/query` takes a package with a version, or a `commit`. `/v1/querybatch` takes up to 1000 questions and answers in the
  same order. Long answers come in pages, with `next_page_token`.
- It answers `{}` with status 200 to everything it has nothing on, also to a package or a commit that doesn't exist.
  So an empty answer counts as clean only when the registry has that version (D017).
- CVEs of C and C++ projects are often under commits only: no package name, ranges of type `GIT`, fixes as commits.
- It has no ecosystem for GitHub repositories, but answers for their commits. For actions it has `GitHub Actions`, GitHub's
  reviewed database, 66 advisories on 2026-12-30:
  - Asked with a version it answers `{}`, also for `tj-actions/changed-files` 45.0.7, which was hijacked. Without one it lists all.
  - Names mind the case: `TJ-Actions/changed-files` gets `{}`.
  - A range without a fix has no end there. The end is in `database_specific.last_known_affected_version_range`.
  - One entry has no range, only the version `1`, meaning the tag `v1`.

**GitHub** (`api.github.com`)
- `/repos/{repo}/commits/refs/tags/{tag}` gives the commit of every tag. The shorter `commits/tags/{tag}` answers 422 for an
  annotated tag, such as whisper.cpp's `v1.9.6`, and works for a lightweight one.
- A repository without published advisories answers its feed with `[]`, so that says nothing about whether it has any.
- People type a feed's package names, ranges and fixes by hand: `llama.cpp` for `ggml-org/llama.cpp`, `All`,
  `2023.09.24 - 2024.07.02`, `< nightly 2023.09.24.003044`, commits, or a range that ends before its fix.
- `/repos/{repo}/compare/{fix}...{ours}` says `ahead` or `identical` when our commit contains the fix, `behind` or `diverged`
  when it doesn't, and answers 404 for a commit it doesn't know. Short commits and tags work. With `per_page=1&page=2` it
  leaves out the changed files: 15 KB for 5046 commits of llama.cpp.
- Ranges seen in feeds on 2026-12-29: `10 <10.2.1 || 3 <3.1.3` (minimatch), `>= 2.0.0 < 5.2.10, >= 6.0.0 < 6.2.9` (ws),
  `2.19.0 - 2.21.0` (Jackson), `7.0.0 < 7.28.0; 8.0.0 < 8.5.0` (undici), `=< 5.8.1`, `≤ 3.4.1`, `>= 8.1.0 and < 10.2.10`.
- One advisory can list several packages, such as the project's forks, each with its own range.
- Calls an hour, by [its documentation](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api) on
  2026-12-30: 60 without a token, 5,000 for a user, 1,000 for a repository's `GITHUB_TOKEN` in Actions (15,000 in Enterprise
  Cloud). For all: 100 at a time, and 900 points a minute, of which a `GET` costs one. A refusal is 403 or 429, with
  `retry-after` or `x-ratelimit-reset`.
- Actions caches, by [its documentation](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching):
  deleted after 7 days without use, never changed once written, and what a pull request writes is not seen by `main`.
- `/rate_limit` can't be trusted: on
  2026-12-30 it said 4988 calls were left while each answer's `x-ratelimit-remaining` said 0 and was refused. So depbook reads those headers.
- `/repos/{repo}/security-advisories` has an `ETag`, also when it is empty. `If-None-Match` gets a 304 that doesn't count against the limit:
  hundreds of such questions used a few dozen calls, for those that have no ETag (2026-12-30). Each takes about 1.2 s all the same.
- GraphQL has `securityAdvisories`, GitHub's reviewed database, and nothing for a repository's own (2026-12-30, read from its schema).

**npm** (`registry.npmjs.org`)
- Release dates are only in the full document of a package. vite's is 39 MB.
  `/{name}/{version}` is a few kilobytes, answers 404 for an unknown one, and takes `HEAD`.

**For `facts`** (2026-12-30, tried on undici, @lit/task, ruff, guava and actions/checkout)
- `api.npmjs.org/downloads/point/last-week/{name}` gives a package's downloads. PyPI and Maven repositories give none.
- GitHub gives the number of contributors only as the last page in the `Link` header of `/repos/{repo}/contributors?per_page=1&anon=1`.
- A Maven repository's `maven-metadata.xml` lists all versions, oldest first, but no dates. Those are the POMs' `Last-Modified`.
- A release of `actions/checkout` is found as `v7.0.1` only: `/releases/tags/7.0.1` answers 404.

**For `compare` and `newest`** (2027-01-01, tried on lodash, jquery, undici, ruff, guava, a webjar and actions/checkout)
- npm's `dist.integrity` is `sha512-` and the hash in base64. A GitHub tarball is packed for each question, so there is no checksum to compare.
- guava releases each version as `-jre` and `-android`, so a suffix alone doesn't make a pre-release.
- 40 archives of lodash took 80 s, 8 at a time. Saying which lines differ in each of them took minutes, so only a named version gets that.

**Gradle:** see [10-ARCHITECTURE](10-ARCHITECTURE.md), under `GRADLE_SCRIPT`.

## The code relies on it, not checked again for this file

- **npm:** `_npmUser` is who published a version, `dist.attestations` its provenance.
- **PyPI:** `/pypi/{name}/{version}/json` has the upload times, `/simple/{name}/` the `provenance` of each file and the
  `project-status`.
- **Maven repositories:** a `.pom`'s `Last-Modified` is the day of its release. A mirror may give the day it copied it.
- **services.gradle.org:** publishes the checksum of each version's `gradle-wrapper.jar`.
