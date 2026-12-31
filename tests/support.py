# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""A made-up project in a temporary folder, with canned answers instead of the network."""

import contextlib
import datetime
import http.client
import io
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import depbook

DECISION = '+++\nversions = ["~1.4.0"]\nscope = "build"\nstatus = "approved"\ndate = 2026-12-26\n+++\nSecret reason\n'
BOOK = '+++\nrepository = "https://github.com/o/a"\nreviewed = "1.4.1"\n+++\n'
TODAY = datetime.date.today()


def ago(days):
    return TODAY - datetime.timedelta(days)


# When npm released each version of the package a
NPM_TIMES = {version: "2026-01-01T00:00:00.000Z" for version in ("1.4.1", "1.5.0", "1.4.1-rc1")}


def osv_advisory(identifier, *aliases, fixed="1.5", name="a"):
    return {
        "id": identifier,
        "aliases": list(aliases),
        "summary": "bad",
        "modified": "2026-01-02T00:00:00Z",
        "published": "2026-01-01T00:00:00Z",
        "database_specific": {"severity": "MODERATE"},
        "affected": [{"package": {"name": name}, "ranges": [{"events": [{"introduced": "0"}, {"fixed": fixed}]}]}],
    }


def feed_advisory(identifier, affected, name="a", fixed="1.6"):
    return {
        "ghsa_id": identifier,
        "cve_id": None,
        "summary": "bad",
        "severity": "high",
        "updated_at": "2026-02-03",
        "published_at": "2026-02-01T00:00:00Z",
        "vulnerabilities": [
            {"package": {"name": name}, "vulnerable_version_range": affected, "patched_versions": fixed}
        ],
    }


class ProjectTest(unittest.TestCase):
    """A project and a depbook repo in a temporary folder, and canned answers for the advisory sources."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        self.root = root = Path(folder.name).resolve()
        # The home folder keeps shared facts for the group work, which the project is in
        self.home, self.project = root / "home", root / "project" / ".depbook"
        (self.home / "work/book").mkdir(parents=True)
        depbook.write(self.project / "config.toml", 'group = "work"\n')
        os.chdir(self.project.parent)
        self.sources = {"registry.npmjs.org": {"time": NPM_TIMES}, "https://api.osv.dev": [], "o/a": []}
        self.repository = {}  # what GitHub says about o/a itself
        self.asked = []
        self.addCleanup(depbook.feed.cache_clear)
        self.addCleanup(depbook.commit_of.cache_clear)
        self.addCleanup(depbook.pom_text.cache_clear)
        self.addCleanup(depbook.released_on.cache_clear)
        for patch in (
            mock.patch.object(depbook, "fetch", self.fetch),
            mock.patch.dict(
                os.environ,
                {
                    "DEPBOOK_HOME": str(self.home),
                    "GRADLE_USER_HOME": str(root / "gradle"),
                    "DEPBOOK_CACHE": str(root / "cache"),
                    "GITHUB_ACTIONS": "",  # there warnings are written another way
                },
            ),
            mock.patch.dict(depbook.GITHUB, {"left": None, "until": 0.0}),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def fetch(self, url, body=None, head=False, text=False, etag="", raw=False):
        self.asked.append((url, body))
        if url.endswith("/repos/o/a"):
            return self.repository, {}
        if "/commits/refs/tags/" in url:
            return {"sha": "c" * 40}, {}
        if "raw.githubusercontent.com" in url:  # an action.yml, which a repository has only when a test says so
            answer = self.sources.get(
                "action.yml", urllib.error.HTTPError(url, 404, "", http.client.HTTPMessage(), None)
            )
            if isinstance(answer, Exception):
                raise answer
            return None, {}
        if "/v1/vulns/" in url:  # OSV's copy of one advisory, which a test puts under its name
            missing = urllib.error.HTTPError(url, 404, "", http.client.HTTPMessage(), None)
            answer = self.sources.get(url.split("/")[-1], missing)
            if isinstance(answer, Exception):
                raise answer
            return answer, {}
        for source, answer in self.sources.items():
            if source not in url:
                continue
            if isinstance(answer, Exception):
                raise answer
            if body and "queries" in body:
                return {
                    "results": [
                        {"vulns": answer} if answer and query["package"]["name"] == "a" else {}
                        for query in body["queries"]
                    ]
                }, {}
            return ({"vulns": answer} if body else answer), {}
        raise OSError(f"404 {url}")

    def run_command(self, *arguments):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = depbook.main(arguments)
        return code, output.getvalue()

    def ours(self, name="npm/a"):
        return self.project / "book" / f"{name}.md"

    def theirs(self, name="npm/a"):
        return self.home / "work/book" / f"{name}.md"

    def decide(self, text=DECISION, name="npm/a"):
        depbook.write(self.project / f"decisions/{name}.md", text)
