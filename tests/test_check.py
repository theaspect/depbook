# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""check: approval, age, warnings and advisories."""

import datetime
from unittest import mock

import depbook
from tests.support import BOOK, DECISION, TODAY, ProjectTest, ago, feed_advisory, osv_advisory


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
        self.sources = {
            "https://api.osv.dev": [osv_advisory("GHSA-1")],
            "o/a": [feed_advisory("GHSA-1", "< 1.2", fixed="1.2")],
        }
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

    def test_accepted_for_some_versions_only(self):
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1")]
        for versions, expected in {"1.4.1": depbook.OK, "~1.4.0": depbook.OK, "1.4.0": depbook.NO}.items():
            self.run_command("accept", "npm:a", "GHSA-1", "not in this one", "--versions", versions)
            code, output = self.check()
            self.assertEqual(code, expected, output)
        self.assertIn("GHSA-1 [accepted only for 1.4.0]", output)
        self.run_command("accept", "npm:a", "GHSA-1", "neither", "--versions", "1.4.0", "--versions", "1.4.1")
        self.assertEqual(self.check()[0], depbook.OK)

    def test_advisories_knows_what_is_accepted(self):
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1")]
        self.assertEqual(self.run_command("advisories")[0], depbook.NO)
        self.run_command("accept", "npm:a", "GHSA-1", "never called")
        for arguments in ((), ("npm:a@1.4.1",)):
            code, output = self.run_command("advisories", *arguments)
            self.assertEqual(code, depbook.OK, output)
            self.assertIn("GHSA-1 [accepted]", output)

    def test_an_acceptance_nobody_needs_is_named(self):
        self.sources["o/a"] = [feed_advisory("GHSA-1", "< 1.2", fixed="1.2")]
        self.run_command("accept", "npm:a", "GHSA-1", "never called")
        self.run_command("accept", "npm:a", "GHSA-2", "no source lists it")
        code, output = self.check()
        self.assertEqual(code, depbook.OK)
        self.assertIn("GHSA-1 is accepted, but doesn't affect 1.4.1", output)
        self.assertNotIn("GHSA-2", output)
        self.sources["o/a"] = [feed_advisory("GHSA-1", "<= 1.2", fixed="")]  # maybe only the last one tried
        depbook.feed.cache_clear()
        self.assertNotIn("is accepted, but", self.check()[1])
        self.sources["o/a"] = [feed_advisory("GHSA-1", "< 1.2", fixed="1.2")]
        depbook.feed.cache_clear()
        for answer in ([osv_advisory("GHSA-1")], OSError("offline")):  # it is needed, or may be
            self.sources["https://api.osv.dev"] = answer
            self.assertNotIn("is accepted, but", self.check()[1])

    def test_a_fix_that_is_a_commit_is_looked_for_in_our_history(self):
        fix = f"compare/c78fb90...{'c' * 40}"
        for answer, expected, text in [
            ({"status": "ahead"}, depbook.OK, "NOT affected, its fix c78fb90 is in the history of b9"),
            ({"status": "identical"}, depbook.OK, "NOT affected"),
            ({"status": "behind"}, depbook.UNSURE, "c78fb90 is not in the history of b9"),
            ({"status": "diverged"}, depbook.UNSURE, "c78fb90 is not in the history of b9"),
            ({}, depbook.UNSURE, "is not in the history"),
            (OSError("rate limit"), depbook.UNSURE, "nobody said whether b9 has c78fb90 (rate limit)"),
        ]:
            self.sources = {
                fix: answer,
                "https://api.osv.dev": [],
                "o/a": [feed_advisory("GHSA-1", "<= 55d4206c8", name="a", fixed=">= c78fb90")],
            }
            depbook.feed.cache_clear()
            code, output = self.run_command("advisories", "github:o/a@b9")
            self.assertEqual(code, expected, output)
            self.assertIn(text, output)

    def test_every_commit_of_a_fix_must_be_there(self):
        self.sources = {"compare/c78fb90": {"status": "ahead"}, "compare/26a48ad": {"status": "diverged"}}
        for patched, expected in {
            "c78fb90": True,
            "c78fb90, 26a48ad": None,
            "c78fb90, a later build": None,
            "20250622": None,  # a date, not a commit
            "": None,
        }.items():
            self.assertIs(depbook.has_fix("o/a", "b9", patched)[0], expected, patched)

    def test_only_a_repository_itself_is_searched_for_a_fix(self):
        self.sources["compare/"] = {"status": "ahead"}  # its tag v1.4.1 may be another package's
        self.sources["o/a"] = [feed_advisory("GHSA-1", "<= 55d4206c8", fixed="c78fb90")]
        self.assertEqual(self.check()[0], depbook.UNSURE)
        self.assertNotIn("compare", str(self.asked))

    def test_a_range_that_ends_before_its_fix_is_not_clean(self):
        self.sources["o/a"] = [feed_advisory("GHSA-1", "< b7437", name="o/a", fixed="b7824")]
        for version, expected in {
            "b7000": depbook.NO,
            "b7500": depbook.UNSURE,
            "b7824": depbook.OK,
            "b12870": depbook.OK,
        }.items():
            code, output = self.run_command("advisories", f"github:o/a@{version}")
            self.assertEqual(code, expected, output)

    def test_a_repositorys_own_feed_is_about_it_whatever_name_it_gives(self):
        for name in ("a", "", None, "something else"):
            self.sources["o/a"] = [feed_advisory("GHSA-1", "< 1.6", name=name)]
            depbook.feed.cache_clear()
            code, output = self.run_command("advisories", "github:o/a@1.4.1")
            self.assertEqual(code, depbook.NO, output)
        self.sources["o/a"] = [feed_advisory("GHSA-1", "") | {"vulnerabilities": []}]
        depbook.feed.cache_clear()
        self.assertEqual(self.run_command("advisories", "github:o/a@1.4.1")[0], depbook.UNSURE)
        fork = feed_advisory("GHSA-1", ">= 1.0", name="a-fork", fixed="")["vulnerabilities"]
        ours = feed_advisory("GHSA-1", "< 1.4", fixed="1.4")
        self.sources["o/a"] = [ours | {"vulnerabilities": ours["vulnerabilities"] + fork}]
        depbook.feed.cache_clear()
        self.assertEqual(self.run_command("advisories", "github:o/a@1.4.1")[0], depbook.OK)

    def test_an_older_branch_is_not_below_its_fix(self):
        self.assertIs(depbook.is_affected("1.9", ">= 2.0, < 2.1", "2.1"), False)
        self.assertIs(depbook.is_affected("1.6", "< 1.5", "1.5, 2.0"), False)
        self.assertIsNone(depbook.is_affected("1.5.1", "< 1.5", ">= 1.5.2"))

    def test_the_fix_ends_a_range_without_an_end(self):
        for version, spec, patched, expected in [
            ("b12870", "All versions before patch", ">= b5662", False),
            ("b5000", "All versions before patch", ">= b5662", None),
            ("1.7", ">= 1.0", "1.6", False),
            ("1.5", ">= 1.0", "1.6", True),
            ("0.9", ">= 1.0", "1.6", False),
            ("1.7", "", "1.6", False),
            ("1.5", "", "1.6", True),
            ("1.7", "", "1.6, 2.1", None),  # which branch it is on, nobody says
            ("1.7", ">= 1.0", "", True),
            ("1.7", "", "", None),
            ("1.7", "<= 55d4206c8", "c78fb90", None),
        ]:
            self.assertIs(depbook.is_affected(version, spec, patched), expected, f"{version}, {spec}, {patched}")

    def test_a_range_without_a_fix_is_not_over_at_its_end(self):
        for version, spec, patched, elsewhere, expected in [
            ("b12870", "<= b7991", "", "", None),
            ("b7000", "<= b7991", "", "", True),
            ("1.6", "< 1.5", "", "", False),  # 1.5 itself is said to be fine
            ("1.6", "= 1.5", "", "", False),  # this one only, such as a hijacked release
            ("1.9", ">= 2.0, <= 2.1", "", "", False),
            ("14.2", "14.0.0", "", "15.5.10, 16.1.5", None),
            ("15.2", "15.0.0", "15.5.10", "15.5.10, 16.1.5", None),
            ("15.5.11", "14.0.0", "", "15.5.10, 16.1.5", False),
            ("16.2", "15.0.0", "15.5.10", "15.5.10, 16.1.5", False),
            ("3.6", "<= 3.5", "", "2.0.5", None),  # the fix of an older branch says nothing
        ]:
            self.assertIs(
                depbook.is_affected(version, spec, patched, elsewhere), expected, f"{version}, {spec}, {patched}"
            )
        lines = [
            feed_advisory("GHSA-1", *line)["vulnerabilities"][0]
            for line in (("1.2.0", "a", ""), ("1.3.0", "a", "1.3.5"))
        ]
        for version, expected in {"1.2.5": depbook.UNSURE, "1.3.2": depbook.UNSURE, "1.4.1": depbook.OK}.items():
            self.sources["o/a"] = [feed_advisory("GHSA-1", "") | {"vulnerabilities": lines}]
            self.sources["registry.npmjs.org"] = {"time": {version: "2026-01-01T00:00:00.000Z"}}
            code, output = self.run_command("advisories", f"npm:a@{version}")
            self.assertEqual(code, expected, output)

    def test_a_feed_may_write_a_name_its_own_way(self):
        for key, name in {"npm:a": " A", "pypi:x-y-z": "X.Y_z", "maven:g:a": "g:a"}.items():
            self.sources["o/a"] = [feed_advisory("GHSA-1", "< 1.6", name=name)]
            self.sources["pypi.org"] = self.sources["repo1.maven.org"] = {}
            package = depbook.parse_package(key)[0]
            depbook.write(self.ours(package), BOOK)
            depbook.feed.cache_clear()
            code, output = self.run_command("advisories", f"{key}@1.4.1")
            self.assertEqual(code, depbook.NO, output)

    def test_a_version_no_registry_has_is_not_clean(self):
        self.assertEqual(self.run_command("advisories", "npm:a@1.4.1")[0], depbook.OK)
        del self.sources["registry.npmjs.org"]
        for package in ("npm:a@1.4.1", "pypi:a@1.4.1", "maven:g:a@1.4.1"):  # OSV answers with nothing to each
            code, output = self.run_command("advisories", package)
            self.assertEqual(code, depbook.UNSURE, output)
            self.assertIn("no registry has 1.4.1", output)
        self.sources["mirror"] = "<project/>"
        self.run_command("config", "maven_urls=https://repo1.maven.org/maven2", "maven_urls=https://mirror")
        self.assertEqual(self.run_command("advisories", "maven:g:a@1.4.1")[0], depbook.OK)

    def test_osv_is_asked_by_commit(self):
        self.sources["https://api.osv.dev"] = [osv_advisory("CVE-1")]
        for version, commit in {"1.4.1": "c" * 40, "d" * 40: "d" * 40}.items():
            code, output = self.run_command("advisories", f"github:o/a@{version}")
            self.assertEqual(code, depbook.NO, output)
            self.assertIn({"commit": commit}, [body for _, body in self.asked])

    def test_osv_not_knowing_a_commit_is_not_clean(self):
        code, output = self.run_command("advisories", "github:o/a@1.4.1")
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("lists nothing for commit cccccccccccc", output)

    def test_an_action_is_checked_in_its_own_feed(self):
        self.decide(name="github/o/a")
        released = {"published_at": "2026-01-01T00:00:00Z"}
        self.sources = {"releases/tags/1.4.1": released, "o/a": [], "https://api.osv.dev": []}
        code, output = self.check(package="github:o/a")
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("publishes no advisories there", output)
        self.sources["o/a"] = [feed_advisory("GHSA-1", "< 1", name="o/a", fixed="1")]
        depbook.feed.cache_clear()
        self.assertEqual(self.check(package="github:o/a")[0], depbook.OK)


class Age(ProjectTest):
    def setUp(self):
        super().setUp()
        self.decide()
        depbook.write(self.ours(), BOOK)

    def released(self, days):
        moment = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days, 60)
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

        def fetch(
            url, body=None, head=False, text=False, etag=""
        ):  # OSV lists it for the package, not for the version that fixes it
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


class Warnings(ProjectTest):
    """Signs that somebody else made the release, and the state of the project."""

    def setUp(self):
        super().setUp()
        self.decide()
        depbook.write(self.ours(), BOOK.replace("reviewed", 'license = "MIT"\nreviewed'))

    def check(self, package="npm:a@1.4.1"):
        return self.run_command("check", package)

    def npm(self, old, new):
        """1.4.0 and then 1.4.1, with 2.0.0 released in between."""
        self.sources["registry.npmjs.org"] = {
            "time": {"1.4.0": "2026-01-01T00:00:00Z", "2.0.0": "2026-01-02T00:00:00Z", "1.4.1": "2026-01-03T00:00:00Z"},
            "versions": {"1.4.0": old, "2.0.0": {}, "1.4.1": new},
        }

    def test_an_install_script_that_changed(self):
        script = {"scripts": {"postinstall": "node install.js"}}
        self.npm(script, script)
        code, output = self.check()
        self.assertEqual(code, depbook.OK)
        self.assertIn("installing runs: node install.js, the same as 1.4.0", output)
        self.npm({"scripts": {"test": "x"}}, script)
        code, output = self.check()
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("Warning install-script: installing now runs: node install.js. In 1.4.0: nothing", output)
        self.run_command("accept", "npm:a", "install-script", "read it: it downloads its own binary")
        code, output = self.check()
        self.assertEqual(code, depbook.OK)
        self.assertIn("install-script [accepted]", output)

    def test_a_new_publisher_without_provenance(self):
        self.npm({"_npmUser": {"name": "ann"}, "dist": {"attestations": {"url": "x"}}}, {"_npmUser": {"name": "eve"}})
        code, output = self.check()
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("Warning publisher: published by eve", output)
        self.assertIn("Warning provenance", output)

    def test_pypi(self):
        self.decide(name="pypi/a")

        def file(name, provenance=None):
            return {"filename": name, "provenance": provenance}

        release = {"info": {}, "urls": [{"upload_time_iso_8601": "2026-01-01T00:00:00Z"}]}
        self.sources = {
            "pypi.org/pypi/a/1.4.1/json": release,
            "https://api.osv.dev": [],
            "pypi.org/simple/a/": {
                "files": [
                    file("a-1.4.0-py3-none-any.whl", "proof"),
                    file("a-1.4.0.tar.gz", "proof"),
                    file("a-1.4.1.tar.gz"),
                ]
            },
        }
        code, output = self.check("pypi:a@1.4.1")
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("Warning install-script: only a source archive", output)
        self.assertIn("Warning provenance", output)
        release["info"] = {"yanked": True, "yanked_reason": "stolen token"}
        code, output = self.check("pypi:a@1.4.1")
        self.assertEqual(code, depbook.NO)
        self.assertIn("stolen token", output)

    def test_the_state_of_the_project(self):
        self.repository = {
            "archived": True,
            "full_name": "eve/a",
            "pushed_at": "2020-01-01T00:00:00Z",
            "license": {"spdx_id": "BUSL-1.1"},
        }
        code, output = self.check()
        self.assertEqual(code, depbook.UNSURE)
        for name in ("archived", "moved", "abandoned", "license"):
            self.assertIn(f"Warning {name}:", output)

    def test_no_answer_is_not_clean_even_when_early(self):
        self.run_command("early", "npm:a@1.4.1", "attacked")
        self.sources["registry.npmjs.org"] = OSError("offline")
        code, output = self.check()
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("nobody looked for signs of a hijack", output)

    def test_maven_repositories_are_asked_in_turn(self):
        self.decide(name="maven/g/a")
        dates = {"plugins.gradle.org": "Thu, 01 Jan 2026 00:00:00 GMT"}

        def fetch(url, body=None, head=False, text=False, etag=""):
            if head:
                found = [date for host, date in dates.items() if host in url]
                if not found:
                    raise OSError("404")
                return None, {"Last-Modified": found[0]}
            return self.fetch(url, body, head)

        with mock.patch.object(depbook, "fetch", fetch):
            self.assertIn("released 2026-01-01", self.check("maven:g:a@1.4.1")[1])
            dates.clear()
            self.assertIn("released 2026-01-01", self.check("maven:g:a@1.4.1")[1])  # it is kept, as it can't change
            self.assertIn("Age: no answer (404)", self.check("maven:g:a@1.4.2")[1])


class Advisories(ProjectTest):
    def test_asks_every_configured_database(self):
        depbook.write(
            self.project / "config.toml",
            'osv_urls = ["https://one", "https://two"]\n[osv_ecosystems]\ncargo = "crates.io"\n',
        )
        self.sources = {"https://one": [], "https://two": [osv_advisory("GHSA-1")]}
        code, output = self.run_command("advisories", "cargo:a@1.0")
        self.assertEqual(code, depbook.NO)
        self.assertIn("one: doesn't list it", output)
        self.assertEqual(self.asked[0][1]["package"], {"ecosystem": "crates.io", "name": "a"})
        self.assertIn("own feed: unknown", output)

    def test_extra_feeds_are_asked_and_pages_are_listed(self):
        depbook.write(
            self.ours(),
            '+++\nrepository = "https://github.com/o/a"\nreviewed = "1.0"\n'
            'feeds = ["https://github.com/o/security", "https://a.org/security.html"]\n+++\n',
        )
        self.sources["o/security"] = [feed_advisory("GHSA-1", "< 2")]
        self.sources["o/a"] = [feed_advisory("GHSA-2", "< 2", name="other")]
        code, output = self.run_command("advisories")  # no arguments: the reviewed versions
        self.assertEqual(code, depbook.NO)
        self.assertIn("github.com/o/security: GHSA-1 affected", output)
        self.assertIn("github.com/o/a: its advisories name other packages: other", output)
        self.assertIn("read by hand: https://a.org/security.html", output)
