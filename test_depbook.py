# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""Run: python -m unittest. No test touches the network."""
import base64
import contextlib
import datetime
import io
import os
import tempfile
import unittest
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
    return {"id": identifier, "aliases": list(aliases), "summary": "bad", "modified": "2026-01-02T00:00:00Z",
            "database_specific": {"severity": "MODERATE"},
            "affected": [{"package": {"name": name}, "ranges": [{"events": [{"introduced": "0"}, {"fixed": fixed}]}]}]}


def feed_advisory(identifier, affected, name="a"):
    return {"ghsa_id": identifier, "cve_id": None, "summary": "bad", "severity": "high", "updated_at": "2026-02-03",
            "vulnerabilities": [{"package": {"name": name}, "vulnerable_version_range": affected,
                                 "patched_versions": "1.6"}]}


class Packages(unittest.TestCase):
    def test_names(self):
        for text, expected in {
            "npm:vite@7.3.8": ("npm/vite", "7.3.8"),
            "npm:@types/react@19.3.0": ("npm/@types/react", "19.3.0"),
            "npm:@types/react": ("npm/@types/react", None),
            "maven:io.netty:netty-bom@4.1.142.Final": ("maven/io.netty/netty-bom", "4.1.142.Final"),
            "pypi:Typing_Extensions": ("pypi/typing-extensions", None),
        }.items():
            self.assertEqual(depbook.parse_package(text), expected)

    def test_rejects_what_could_leave_the_book(self):
        for text in ("vite", "npm:", "npm:../../x", "npm:/etc/x", "npm:a\\b", "npm:vite@", "npm:a//b"):
            with self.assertRaises(depbook.DepbookError, msg=text):
                depbook.parse_package(text)


class Ranges(unittest.TestCase):
    def test_in_range(self):
        for version, spec, expected in [
            ("2.19.5", "[2.19.0, 2.20)", True),
            ("2.20.0", "[2.19.0, 2.20)", False),
            ("2.20", "[2.19.0, 2.20]", True),
            ("4.1.142.Final", "[4.1.137.Final, 4.2)", True),
            ("9.0", "[2,)", True),
            ("1.4.9", "~1.4.0", True),
            ("1.5.0", "~1.4.0", False),
            ("1.9.0", "^1.4.0", True),
            ("2.0.0", "^1.4.0", False),
            ("0.9.0", "^0.8.3", False),
            ("0.0.4", "^0.0.3", False),
            ("1.4.7", ">=1.4,<1.5", True),
            ("1.10", ">=1.4,<1.5", False),
            ("7.3.8", "7.3.8", True),
            ("7.3.80", "7.3.8", False),
            ("sha256:ab", "sha256:ab", True),
            # As GitHub's advisories write them
            ("4.1.100.Final", "<=4.1.141.Final", True),
            ("40.0.0", "< v40.2.3", True),
            ("1.2.3", "= 1.2.3", True),
            ("2.8.0", ">=2.7.0 <=2.9.16", True),
            ("7.3.8", ">=2.7.0 <=2.9.16", False),
            ("4.1.100.Final", "4.1.91.Final =< 4.1.117.Final", None),
            ("7.3.8", "8.4.0-beta.1", False),
            ("7.3.8", ">= 8.0.0-rc1, < 8.2", False),
            # We don't guess
            ("1.5.0-rc1", "~1.4.0", None),
            ("1.5.0", "< 1.5.0-rc1", None),
            ("1.4.1", "~=1.4", None),
            ("1.4.1", "whatever", None),
            ("4.1.5", "4.1.x", None),
            ("4.1.5", "", None),
            ("135286a7b3", ">= 1.0", None),
        ]:
            self.assertIs(depbook.in_range(version, spec), expected, f"{version} in {spec}")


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
        self.asked = []
        self.addCleanup(depbook.feed.cache_clear)
        for patch in (mock.patch.object(depbook, "fetch", self.fetch),
                      mock.patch.dict(os.environ, {"DEPBOOK_HOME": str(self.home)})):
            patch.start()
            self.addCleanup(patch.stop)

    def fetch(self, url, body=None, head=False):
        self.asked.append((url, body))
        for source, answer in self.sources.items():
            if source not in url:
                continue
            if isinstance(answer, Exception):
                raise answer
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


class Sync(ProjectTest):
    def test_follows_the_side_that_changed(self):
        depbook.write(self.ours(), "+++\n+++\none")
        self.run_command("sync")
        self.assertEqual(self.theirs().read_text(), "+++\n+++\none")
        depbook.write(self.theirs(), "+++\n+++\ntwo")
        self.run_command("sync")
        self.assertEqual(self.ours().read_text(), "+++\n+++\ntwo")
        depbook.write(self.ours(), "+++\n+++\nthree")
        self.run_command("sync")
        self.assertEqual(self.theirs().read_text(), "+++\n+++\nthree")

    def test_leaves_a_conflict_alone(self):
        depbook.write(self.ours(), "+++\n+++\none")
        self.run_command("sync")
        depbook.write(self.ours(), "+++\n+++\nmine")
        depbook.write(self.theirs(), "+++\n+++\nyours")
        for _ in range(2):  # a second run must not take the first as a sync
            code, output = self.run_command("sync")
            self.assertEqual(code, depbook.NO)
            self.assertIn("CONFLICT", output)
        self.assertEqual((self.ours().read_text(), self.theirs().read_text()), ("+++\n+++\nmine", "+++\n+++\nyours"))

    def test_does_not_bring_back_what_the_shared_book_removed(self):
        depbook.write(self.ours(), "+++\n+++\none")
        self.run_command("sync")
        self.theirs().unlink()
        self.assertEqual(self.run_command("sync")[0], depbook.NO)
        self.assertFalse(self.theirs().exists())

    def test_takes_only_what_the_project_uses_and_never_shares_decisions(self):
        self.decide()
        depbook.write(self.theirs("npm/a"), "a")
        depbook.write(self.theirs("npm/other"), "other")
        self.run_command("sync")
        self.assertTrue(self.ours("npm/a").exists())
        self.assertFalse(self.ours("npm/other").exists())
        shared = "".join(path.read_text() for path in self.home.rglob("*") if path.is_file())
        self.assertNotIn("Secret", shared)

    def test_dry_run_writes_nothing(self):
        depbook.write(self.ours(), "+++\n+++\none")
        self.assertIn("push", self.run_command("sync", "--dry-run")[1])
        self.assertFalse(self.theirs().exists())
        self.assertFalse((self.project / "sync.json").exists())


class Check(ProjectTest):
    def setUp(self):
        super().setUp()
        self.decide()
        depbook.write(self.ours(), BOOK)

    def check(self, version="1.4.1", package="npm:a"):
        return self.run_command("check", f"{package}@{version}")

    def test_approval(self):
        self.assertEqual(self.check()[0], depbook.OK)
        self.assertEqual(self.check("1.5.0")[0], depbook.NO)
        self.assertEqual(self.check("1.4.1-rc1")[0], depbook.UNSURE)
        self.assertEqual(self.check(package="npm:b")[0], depbook.NO)
        self.decide(DECISION.replace("approved", "rejected"))
        self.assertEqual(self.check()[0], depbook.NO)

    def test_either_source_is_enough_and_the_disagreement_shows(self):
        self.sources["o/a"] = [feed_advisory("GHSA-1", "< 1.6")]
        code, output = self.check()
        self.assertEqual(code, depbook.NO)
        self.assertIn("GHSA-1 [SOURCES DISAGREE]", output)
        self.assertIn("api.osv.dev: doesn't list it", output)
        self.sources = {"https://api.osv.dev": [osv_advisory("GHSA-1")], "o/a": [feed_advisory("GHSA-1", "< 1.2")]}
        depbook.feed.cache_clear()
        code, output = self.check()
        self.assertEqual(code, depbook.NO)
        self.assertIn("api.osv.dev: GHSA-1 affected, medium, fixed in 1.5", output)
        self.assertIn("github.com/o/a: GHSA-1 NOT affected", output)

    def test_an_advisory_under_two_ids_counts_once(self):
        self.sources["https://api.osv.dev"] = [osv_advisory("PYSEC-1", "CVE-1"), osv_advisory("GHSA-1", "CVE-1")]
        self.sources["o/a"] = [feed_advisory("GHSA-1", "< 1.6")]
        output = self.check()[1]
        self.assertIn("npm/a@1.4.1: 1 (asked", output)
        self.assertNotIn("DISAGREE", output)

    def test_a_silent_or_unreadable_source_is_never_clean(self):
        self.sources["o/a"] = [feed_advisory("GHSA-1", "some versions")]
        self.assertEqual(self.check()[0], depbook.UNSURE)
        self.sources["o/a"] = OSError("rate limit")
        depbook.feed.cache_clear()
        code, output = self.check()
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("rate limit", output)

    def test_accepted_until_its_date(self):
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1")]
        self.run_command("accept", "npm:a", "GHSA-1", "the code isn't ours", "--until", str(ago(-1)))
        code, output = self.check()
        self.assertEqual(code, depbook.OK)
        self.assertIn("[accepted]", output)
        self.run_command("accept", "npm:a", "GHSA-1", "the code isn't ours", "--until", str(TODAY))
        self.assertEqual(self.check()[0], depbook.NO)
        self.assertIn("GHSA-1 was accepted until", self.run_command("stale")[1])

    def test_an_action_is_checked_in_its_own_feed_only(self):
        self.decide(name="github/o/a")
        self.sources = {"releases/tags/1.4.1": {"published_at": "2026-01-01T00:00:00Z"}, "o/a": []}
        code, output = self.check(package="github:o/a")
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("publishes no advisories there", output)
        self.sources["o/a"] = [feed_advisory("GHSA-1", "< 1", name="o/a")]
        depbook.feed.cache_clear()
        self.assertEqual(self.check(package="github:o/a")[0], depbook.OK)
        self.assertNotIn("osv.dev", str(self.asked))


class Age(ProjectTest):
    def setUp(self):
        super().setUp()
        self.decide()
        depbook.write(self.ours(), BOOK)

    def released(self, days):
        moment = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days, 60)
        self.sources["registry.npmjs.org"] = {"time": {"1.4.1": moment.isoformat()}}

    def check(self):
        return self.run_command("check", "npm:a@1.4.1")

    def test_waits(self):
        self.released(13)
        code, output = self.check()
        self.assertEqual(code, depbook.NO)
        self.assertIn("Too new: wait until", output)
        self.released(14)
        self.assertEqual(self.check()[0], depbook.OK)

    def test_a_package_can_wait_longer(self):
        self.released(20)
        self.run_command("set", "npm:a", "min_age_days=30")
        self.assertEqual(self.check()[0], depbook.NO)

    def test_a_critical_fix_waits_less(self):
        self.released(4)
        critical = osv_advisory("GHSA-1", fixed="1.4.1")
        critical["database_specific"]["severity"] = "CRITICAL"

        def fetch(url, body=None, head=False):  # OSV lists it for the package, not for the version that fixes it
            if body and "version" not in body:
                return {"vulns": [critical]}, {}
            return self.fetch(url, body, head)

        with mock.patch.object(depbook, "fetch", fetch):
            code, output = self.check()
            self.assertEqual(code, depbook.OK)
            self.assertIn("it fixes critical GHSA-1", output)
            self.released(2)
            self.assertEqual(self.check()[0], depbook.NO)
            critical["database_specific"]["severity"] = "HIGH"
            self.released(4)
            self.assertEqual(self.check()[0], depbook.NO)

    def test_the_projects_own_feed_cannot_shorten_the_wait(self):
        self.released(4)
        claimed = feed_advisory("GHSA-1", "< 1.4.1")
        claimed["severity"], claimed["vulnerabilities"][0]["patched_versions"] = "critical", "1.4.1"
        self.sources["o/a"] = [claimed]
        self.assertEqual(self.check()[0], depbook.NO)

    def test_one_version_can_go_early(self):
        self.released(0)
        self.run_command("early", "npm:a@1.4.1", "we are being attacked")
        self.assertEqual(self.check()[0], depbook.OK)
        self.run_command("early", "npm:a@1.4.1", "--drop")
        self.assertEqual(self.check()[0], depbook.NO)

    def test_an_unknown_date_is_not_old_enough(self):
        self.sources["registry.npmjs.org"] = {"time": {}}
        self.assertEqual(self.check()[0], depbook.UNSURE)
        self.run_command("set", "npm:a", "min_age_days=0")
        self.assertEqual(self.check()[0], depbook.OK)


def facts(text, checked):
    return f"+++\nchecked = {checked}\n+++\n{text}"


class Repos(ProjectTest):
    """~/.depbook is a file: no shared facts, only the projects to watch."""

    def setUp(self):
        super().setUp()
        (self.home / "work/book").rmdir()
        (self.home / "work").rmdir()
        self.home.rmdir()
        self.decide()
        self.other = self.watch("other", 'group = "work"\n')

    def watch(self, name, config):
        """A project on the list; returns the path of its facts on the package a."""
        folder = self.root / name
        depbook.write(folder / ".depbook/config.toml", config)
        self.assertEqual(self.run_command("repos", "add", str(folder))[0], depbook.OK)
        return folder / ".depbook/book/npm/a.md"

    def test_takes_what_is_newer_and_writes_only_here(self):
        self.assertTrue(self.home.is_file())
        self.assertIn("missing", self.run_command("sync")[1])
        depbook.write(self.other, facts("one", ago(9)))
        self.assertIn("Facts, from other", self.run_command("show", "npm:a")[1])
        self.assertIn("copy      npm/a from other", self.run_command("sync")[1])
        depbook.write(self.other, facts("two", ago(5)))
        self.assertIn("pull      npm/a from other", self.run_command("sync")[1])
        self.assertIn("two", self.ours().read_text())
        depbook.write(self.ours(), facts("ours", ago(1)))
        self.assertEqual(self.run_command("sync"), (depbook.OK, ""))  # the other project takes it on its own sync
        self.assertIn("two", self.other.read_text())

    def test_our_own_words_are_never_overwritten(self):
        depbook.write(self.ours(), facts("ours", ago(9)))
        self.run_command("sync")
        depbook.write(self.other, facts("theirs", ago(1)))
        for _ in range(2):
            code, output = self.run_command("sync")
            self.assertEqual(code, depbook.NO)
            self.assertIn("CONFLICT  npm/a: other", output)
        self.assertIn("ours", self.ours().read_text())
        self.assertEqual(self.run_command("take", "npm:a", "other")[0], depbook.OK)
        self.assertEqual(self.run_command("sync"), (depbook.OK, ""))
        self.assertIn("theirs", self.ours().read_text())

    def test_the_newest_of_several_wins(self):
        depbook.write(self.other, facts("older", ago(5)))
        depbook.write(self.watch("third", 'group = "work"\n'), facts("newer", ago(2)))
        self.assertIn("from third", self.run_command("sync")[1])

    def test_groups_stay_apart_unless_the_source_is_public(self):
        personal = self.watch("personal", 'group = "personal"\n')
        depbook.write(personal, facts("personal", ago(1)))
        self.assertIn("missing", self.run_command("sync")[1])
        self.assertIn("Nobody has facts", self.run_command("show", "npm:a")[1])
        self.assertEqual(self.run_command("take", "npm:a", "personal")[0], depbook.UNSURE)
        depbook.write(personal.parents[2] / "config.toml", 'group = "personal"\npublic = true\n')
        self.assertIn("from personal", self.run_command("sync")[1])
        # The other way round, this project isn't public
        os.chdir(personal.parents[3])
        personal.unlink()
        depbook.write(personal.parents[2] / "decisions/npm/a.md", DECISION)
        self.assertIn("missing", self.run_command("sync")[1])

    def test_a_project_without_a_group_shares_nothing(self):
        depbook.write(self.other, facts("one", ago(9)))
        depbook.write(self.other.parents[2] / "config.toml", "")
        depbook.write(self.project / "config.toml", "")
        self.assertIn("Nobody has facts", self.run_command("show", "npm:a")[1])
        self.assertIn("Which group", self.run_command("sync")[1])

    def test_share_turns_the_file_into_a_folder(self):
        depbook.write(self.other, facts("one", ago(9)))
        self.assertEqual(self.run_command("share", "work")[0], depbook.OK)
        self.assertTrue((self.home / "repos.toml").is_file())
        self.assertIn("copy      npm/a from other", self.run_command("sync")[1])
        self.assertIn("one", self.theirs().read_text())  # what one project finds, the group gets
        output = self.run_command("repos")[1]
        self.assertIn("group work, 1 packages, read here", output)
        self.run_command("share", "personal", "--public")
        depbook.write(self.home / "personal/book/npm/a.md", facts("two", ago(1)))
        self.assertIn("pull      npm/a from shared personal", self.run_command("sync")[1])

    def test_the_home_folder_is_not_a_project(self):
        self.run_command("share", "work")
        with mock.patch.dict(os.environ, {"DEPBOOK_HOME": str(self.root / ".depbook")}):
            (self.root / ".depbook").mkdir()
            os.chdir(self.root)
            self.assertIn("No .depbook folder", self.run_command("list")[1])

    def test_the_list(self):
        self.assertIn("install depbook there first", self.run_command("repos", "add", str(self.root))[1])
        self.assertIn("other: ", self.run_command("repos")[1])
        self.run_command("repos", "remove", "other")
        self.assertNotIn("other: ", self.run_command("repos")[1])
        self.assertTrue(self.other.parents[2].is_dir())


class Advisories(ProjectTest):
    def test_asks_every_configured_database(self):
        depbook.write(self.project / "config.toml",
                      'osv_urls = ["https://one", "https://two"]\n[osv_ecosystems]\ncargo = "crates.io"\n')
        self.sources = {"https://one": [], "https://two": [osv_advisory("GHSA-1")]}
        code, output = self.run_command("advisories", "cargo:a@1.0")
        self.assertEqual(code, depbook.NO)
        self.assertIn("one: doesn't list it", output)
        self.assertEqual(self.asked[0][1]["package"], {"ecosystem": "crates.io", "name": "a"})
        self.assertIn("own feed: unknown", output)

    def test_extra_feeds_are_asked_and_pages_are_listed(self):
        depbook.write(self.ours(), '+++\nrepository = "https://github.com/o/a"\nreviewed = "1.0"\n'
                                   'feeds = ["https://github.com/o/security", "https://a.org/security.html"]\n+++\n')
        self.sources["o/security"] = [feed_advisory("GHSA-1", "< 2")]
        self.sources["o/a"] = [feed_advisory("GHSA-2", "< 2", name="other")]
        code, output = self.run_command("advisories")  # no arguments: the reviewed versions
        self.assertEqual(code, depbook.NO)
        self.assertIn("github.com/o/security: GHSA-1 affected", output)
        self.assertIn("github.com/o/a: its advisories name other packages: other", output)
        self.assertIn("read by hand: https://a.org/security.html", output)


class Editing(ProjectTest):
    def test_config_rejects_a_misspelled_setting(self):
        depbook.write(self.project / "config.toml", "stale_day = 3\n")
        code, output = self.run_command("stale")
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("stale_day is unknown", output)

    def test_stale(self):
        depbook.write(self.ours("npm/old"), f"+++\nchecked = {ago(200)}\n+++\n")
        depbook.write(self.ours("npm/new"), f"+++\nchecked = {ago(1)}\n+++\n")
        depbook.write(self.ours("npm/never"), "+++\n+++\n")
        self.decide(f'+++\nstatus = "proposed"\ndate = {ago(20)}\n+++\n', "npm/waiting")
        self.decide(f'+++\nstatus = "approved"\n[remind]\n{TODAY} = "now"\n{ago(-1)} = "later"\n+++\n', "npm/remind")
        code, output = self.run_command("stale")
        self.assertEqual(code, depbook.NO)
        self.assertEqual([line.split(":")[0] for line in output.splitlines()],
                         ["npm/never", "npm/old", "npm/remind", "npm/waiting"])
        depbook.write(self.project / "config.toml", "stale_days = 300\n")
        self.assertNotIn("npm/old", self.run_command("stale")[1])

    def test_add_proposes_and_never_overwrites(self):
        self.assertEqual(self.run_command("add", "npm:a@1.4.1", "--versions", "~1.4.0")[0], depbook.OK)
        self.assertIn("npm/a: proposed ~1.4.0", self.run_command("list")[1])
        self.assertIn("npm/a: nobody has checked its facts", self.run_command("stale")[1])
        self.assertIn("exists", self.run_command("add", "npm:a@1.4.1")[1])

    def decision(self):
        return depbook.header(self.project / "decisions/npm/a.md")

    def test_a_decision_from_proposal_to_rejection(self):
        self.run_command("add", "npm:a@1.4.1", "--why", 'For "speed"')
        self.assertEqual((self.decision()["status"], self.decision()["versions"]), ("proposed", ["1.4.1"]))
        self.run_command("approve", "npm:a", "--versions", "~1.4.0", "--versions", "[2, 3)")
        self.assertEqual((self.decision()["status"], self.decision()["date"]), ("approved", TODAY))
        self.assertEqual(self.decision()["versions"], ["~1.4.0", "[2, 3)"])
        self.run_command("set", "npm:a", "scope=tool")
        self.assertEqual(self.decision()["status"], "approved")
        self.run_command("set", "npm:a", "versions=^1.4.0")  # a wider range needs a new yes
        self.assertEqual(self.decision()["status"], "proposed")
        self.run_command("reject", "npm:a", "abandoned")
        self.assertEqual(self.decision()["status"], "rejected")
        text = self.run_command("show", "npm:a")[1]
        self.assertIn('For "speed"', text)
        self.assertIn("abandoned", text)

    def test_set_changes_facts(self):
        self.run_command("add", "npm:a@1.4.1")
        self.run_command("set", "npm:a", "license=MIT", "checked=today",
                         "feeds=https://github.com/o/x", "feeds=https://y")
        facts = depbook.header(self.ours())
        self.assertEqual((facts["license"], facts["checked"], facts["reviewed"]), ("MIT", TODAY, "1.4.1"))
        self.assertEqual(facts["feeds"], ["https://github.com/o/x", "https://y"])
        for wrong in ("licence=MIT", "checked=soon", "min_age_days=few", "license"):
            self.assertEqual(self.run_command("set", "npm:a", wrong)[0], depbook.UNSURE, wrong)

    def test_remind(self):
        self.decide()
        self.run_command("remind", "npm:a", str(TODAY), "look at 1.5")
        self.run_command("remind", "npm:a", str(TODAY), "and its license")
        self.assertIn(f"reminder of {TODAY}: look at 1.5; and its license", self.run_command("stale")[1])
        self.run_command("remind", "npm:a", str(TODAY), "--drop")
        self.assertNotIn("reminder", self.run_command("stale")[1])
        self.assertIn("Start one with add", self.run_command("remind", "npm:b", str(TODAY), "x")[1])

    def test_config(self):
        output = self.run_command("config", "stale_days=30", "public=true", "osv_ecosystems=cargo:crates.io")[1]
        for line in ('group = "work"', "stale_days = 30", "public = true", '"cargo" = "crates.io"', '"npm" = "npm"'):
            self.assertIn(line, output)
        self.assertNotIn("min_age_days", depbook.read(self.project / "config.toml"))  # only what was set

    def test_the_skill_describes_every_command(self):
        skill = depbook.read(Path(depbook.__file__).with_name("SKILL.md"))
        commands = next(action for action in depbook.build_parser()._actions if action.choices)
        for name, command in commands.choices.items():
            self.assertIn(f"`{name}", skill)
            for action in command._actions:
                for option in action.option_strings:
                    if option not in ("-h", "--help"):
                        self.assertIn(option, skill, f"{name} {option}")
        for setting in depbook.CONFIG | depbook.FACT_FIELDS | depbook.DECISION_FIELDS:
            self.assertIn(f"`{setting}`", skill)

    def test_remove_leaves_the_shared_book(self):
        self.decide()
        depbook.write(self.ours(), "+++\n+++\none")
        self.run_command("sync")
        self.assertEqual(self.run_command("remove", "npm:a")[0], depbook.OK)
        self.assertEqual(self.run_command("list")[1], "")
        self.assertTrue(self.theirs().exists())
        self.assertEqual(self.run_command("sync")[1], "")
        self.assertEqual(self.run_command("remove", "npm:a")[0], depbook.UNSURE)

    def installed(self):
        """Installs v1 of the tool into a new project; returns a reader of its script."""
        self.clone = self.root / "clone"
        for name in depbook.TOOL:
            depbook.write(self.clone / name, "v1")
        patch = mock.patch.object(depbook, "HERE", self.clone)
        patch.start()
        self.addCleanup(patch.stop)
        project = self.project.parent / "new"
        project.mkdir()
        self.assertEqual(self.run_command("install", str(project), "--group", "work")[0], depbook.OK)
        self.assertTrue((project / ".depbook").is_dir())
        os.chdir(project)
        return (project / depbook.TOOL_FOLDER / "depbook.py").read_text

    def test_update_reads_one_commit_from_github(self):
        script = self.installed()
        self.sources = {"/commits/main": {"sha": "abc"},
                        "?ref=abc": {"content": base64.b64encode(b"v2\r\n").decode()}}
        code, output = self.run_command("update")
        self.assertEqual((code, script()), (depbook.OK, "v2\n"))
        self.assertIn("https://github.com/theaspect/depbook/tree/abc", output)
        self.assertIn("Already up to date", self.run_command("update")[1])

    def test_update_that_fails_halfway_writes_nothing(self):
        script = self.installed()
        self.sources = {"/commits/main": {"sha": "abc"}, "LICENSE": OSError("offline"),
                        "?ref=abc": {"content": base64.b64encode(b"v2").decode()}}
        self.assertEqual(self.run_command("update")[0], depbook.UNSURE)
        self.assertEqual(script(), "v1")

    def test_update_from_a_clone(self):
        script = self.installed()
        depbook.write(self.clone / "depbook.py", "v2")
        self.assertEqual(self.run_command("update", "--clone", str(self.clone))[0], depbook.OK)
        self.assertEqual(script(), "v2")
        self.assertEqual(self.asked, [])

    def test_show_says_when_only_the_shared_book_has_it(self):
        depbook.write(self.theirs(), "+++\n+++\nfacts")
        code, output = self.run_command("show", "npm:a")
        self.assertEqual(code, depbook.OK)
        self.assertIn("not approved here", output)
        self.assertIn("facts", output)

    def test_list_filters(self):
        self.decide()
        depbook.write(self.ours("npm/b"), "facts")
        self.assertEqual(self.run_command("list")[1].splitlines(), [
            "npm/a: approved ~1.4.0 (build, 2026-12-26), no facts",
            "npm/b: no decision",
        ])
        self.assertEqual(len(self.run_command("list", "APPROVED")[1].splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
