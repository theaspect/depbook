# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""advisories: which versions it asks about, what it leaves out, and how it reads the ranges people write."""

import http.client
import io
import json
import os
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import depbook
from tests.support import BOOK, DECISION, ProjectTest, feed_advisory, osv_advisory


class HandwrittenRanges(unittest.TestCase):
    def affected(self, version, spec, patched="", elsewhere=""):
        return depbook.is_affected(version, spec, patched, elsewhere)

    def test_alternatives(self):
        ws = ">= 2.0.0 < 5.2.10, >= 6.0.0 < 6.2.9, >= 7.0.0 < 7.5.16, >= 8.0.0 < 8.23.4"
        minimatch = "10 <10.2.1 || 3 <3.1.3"
        for version, spec, expected in [
            ("5.0.0", ws, True),
            ("7.5.14", ws, True),
            ("8.23.0", ws, True),
            ("5.2.10", ws, False),
            ("7.5.16", ws, False),
            ("1.0.0", ws, False),
            ("10.2.0", minimatch, True),
            ("3.1.2", minimatch, True),
            ("3.1.5", minimatch, False),
            ("11.0.10", minimatch, False),
            ("2.18.6", "2.19.0 - 2.21.0", False),
            ("2.21.0", "2.19.0 - 2.21.0", True),
            ("2.23.0", "2.19.0 - 2.21.0", None),  # no fix named: maybe only the last one tried
            ("5.0.3", "<1.1.17, 4.0.0 - 5.0.7", True),
            ("3.4.2", "3.4.1, 3.4.2", True),
            ("8.14.1", "=< 5.8.1", None),
            ("5.8.0", "=< 5.8.1", True),
            ("3.4.1", "\u2264 3.4.1 ", True),
            ("9.0.0", ">= 8.1.0 and < 10.2.10", True),
            ("11.0.4", ">= 8.1.0 and < 10.2.10", False),
            ("7.0.0", "< 7.5, >= 7.0", True),  # one range, in another order
            ("6.0.0", "< 7.5, >= 7.0", False),
            ("1.0.0", ">= 0.5 || all versions", True),
            ("0.1.0", ">= 0.5 || all versions", None),
            ("4.1.100.Final", "4.1.91.Final =< 4.1.117.Final", True),
            ("3.3.0", ">=8.0.0<=8.3.0", False),
            ("8.1.0", ">=8.0.0<=8.3.0", True),
            ("7.29.7", "8.0.0-alpha.0 - 8.0.0-alpha.3", False),
            ("6.1.0", "< 5.28.3; >= 6.0.0 < 6.11.0", True),
            ("5.29.0", "< 5.28.3; >= 6.0.0 < 6.11.0", False),
        ]:
            self.assertIs(self.affected(version, spec), expected, f"{version} in {spec}")

    def test_a_version_before_the_sign_is_the_start(self):
        undici, fixes = "< 6.27.0; 7.0.0 < 7.28.0; 8.0.0 < 8.5.0   ", "6.27.0; 7.28.0; 8.5.0"
        commas = undici.replace(";", ",")
        for version, spec, patched, expected in [
            ("6.26.0", undici, fixes, True),
            ("6.27.0", undici, fixes, False),
            ("7.0.0", undici, fixes, True),
            ("7.27.9", undici, fixes, True),
            ("7.28.0", undici, fixes, False),
            ("7.30.5", undici, fixes, False),
            ("8.4.9", undici, fixes, True),
            ("8.5.0", undici, fixes, False),
            ("7.27.9", commas, fixes, True),
            ("7.30.5", commas, fixes, False),
            ("7.30.5", "8.0.0 < 8.5.0", "8.5.0", False),
            ("7.30.5", "7.23.0 < 7.28.0; < 8.2.0", "7.28.0; 8.2.0", None),  # does < 8.2.0 mean 8 only?
            ("7.3.0", "7.5.0 < 7.1.0", "", None),  # the start is above the end
            ("1.7.0", "1.0 < 1.5 < 2.0", "", True),
        ]:
            self.assertIs(self.affected(version, spec, patched), expected, f"{version} in {spec}, {patched}")

    def test_one_bound_in_each_direction(self):
        for version, spec, patched, expected in [
            ("2.0.2", "< 1.2.4, < 2.0.5", "1.2.4, 2.0.5", True),
            ("1.2.4", "< 1.2.4, < 2.0.5", "1.2.4, 2.0.5", False),
            ("2.0.5", "< 1.2.4, < 2.0.5", "1.2.4, 2.0.5", False),
            ("7.4.3", "<7.0.10, <7.4.4, <8.0.1", "", True),
            ("2.2.0", ">= 2.0.0 < 2.5.0, >= 1.0.0 < 1.5.0", "2.5.0, 1.5.0", True),
            ("1.2.0", ">= 2.0.0 < 2.5.0, >= 1.0.0 < 1.5.0", "2.5.0, 1.5.0", True),
            ("1.2.3", "= 1.2.3, = 1.2.4", "", True),
            ("1.1.0", ">= 1.0.0 < 1.2.0, = 1.5.0", "1.2.0, 1.5.1", True),
            ("4.1.134.Final", "<= 4.1.134.Final, <= 4.2.14.Final", "4.1.135.Final, 4.2.15.Final", True),
            ("4.1.135.Final", "<= 4.1.134.Final, <= 4.2.14.Final", "4.1.135.Final, 4.2.15.Final", False),
            ("28.0.4", ">= 27.0.0, >= 28.0.0, >= 29.0.0", "27.1.9, 28.0.5, 29.0.1", True),
            ("28.0.6", ">= 27.0.0, >= 28.0.0, >= 29.0.0", "27.1.9, 28.0.5, 29.0.1", False),
            ("7.4.3", "<7.0.10, 7.1-7.4.3, 8.0", "7.0.10, 7.4.4, 8.0.1", True),
            ("10.0.1", "7.2.2-9.4.38, 10.0.0.alpha0-10.0.1", "9.4.39, 10.0.2", True),
            ("15.1.1", ">= 13.0.0 < 14.2.21, >= 15.0.0 < 15.1.1", "15.1.2, 14.2.21", None),
            ("4.2.11", "<= 4.1.131, <= 4.2.10", "4.1.132, 4.2.12", None),
            ("1.5.0", "[1.0,2.0)", "2.0", True),
            ("3.5.0", "[1.0,2.0), [3.0,4.0)", "2.0, 4.0", True),
            ("2.5.0", "[1.0,2.0), [3.0,4.0)", "2.0, 4.0", False),
        ]:
            self.assertIs(self.affected(version, spec, patched), expected, f"{version} in {spec}, {patched}")

    def test_words_are_no_fix(self):
        for patched in ("None", "N/A", "none yet", "master", "1234abcd", "End of Support; will not be patched"):
            self.assertIsNone(self.affected("1.6.0", "<= 1.5.0", patched), patched)
        self.assertIsNone(self.affected("b8000", "<= b7991", "c78fb90"))  # then the history is asked

    def test_a_fix_for_something_else_proves_nothing(self):
        for version, spec, patched, elsewhere, expected in [
            ("11.15.0", "<= 11.15.0", "11.15.0", "", None),  # it contradicts itself
            ("4.1.8", ">= 4.1.6, < 4.3.0", "4.3.0", "4.1.5, 4.3.0", True),  # broken again after 4.1.5
            ("2.9.0", "< 3.0.0", "2.5.1, 3.0.0", "", None),
            ("2.4.0", "< 3.0.0", "2.5.1, 3.0.0", "", True),
        ]:
            self.assertIs(self.affected(version, spec, patched, elsewhere), expected, f"{version} in {spec}, {patched}")

    def test_an_approval_is_never_read_as_alternatives(self):
        self.assertIs(depbook.in_range("5.0", "<1, >=2"), False)

    def test_the_fix_of_its_own_line_counts(self):
        netty = "4.2.16.Final,4.1.136.Final"
        for version, spec, patched, elsewhere, expected in [
            ("4.1.142.Final", "<= 4.2.15.Final", "4.2.16.Final", netty, False),
            ("4.1.135.Final", ">= 4.1.132.Final", "4.1.136.Final", netty, True),
            ("4.1.135.Final", "<= 4.2.15.Final", "4.2.16.Final", netty, True),
            ("4.2.10.Final", "<= 4.2.15.Final", "4.2.16.Final", netty, True),
            ("4.37.2", ">= 4.0.0, <7.6.0", "7.6.0, 4.37.2, 5.14.2", "", False),
            ("4.37.1", ">= 4.0.0, <7.6.0", "7.6.0, 4.37.2, 5.14.2", "", True),
            ("3.3.5", ">= 1.0.0, <= 4.0.1", "2.8.3, 3.3.4, 4.0.2", "", False),
            ("3.3.5", ">= 1.0.0, <= 4.0.1", "2.8.3, 4.0.2", "", True),
            ("4.4.0", ">= 4.2, < 5.0.1", "5.0.1", "4.1.5,5.0.1", True),  # 4.1.5 fixed another range
            ("4.3.0", ">= 4.2, <= 4.3.1", "", "4.1.5", True),  # and this one has no fix
            ("4.2.0-rc1", "< 4.3", "4.3", "4.3", True),
            ("3.1.9", "<= 3.1.4", "4.1.2; 3.1.5; 2.4.4", "", False),
            ("0.27.12", ">=0.24.0 <= 0.34.51", "0.26.9 0.27.12 0.34.52", "", False),
            ("0.27.11", ">=0.24.0 <= 0.34.51", "0.26.9 0.27.12 0.34.52", "", True),
            ("5.10.0", "all before the fix", "^1.28.2 || ^2.0.6 || >=5.9.2", "", False),
            ("5.8.0", "all before the fix", "^1.28.2 || ^2.0.6 || >=5.9.2", "", None),
        ]:
            self.assertIs(self.affected(version, spec, patched, elsewhere), expected, f"{version} in {spec}, {patched}")


def reviewed(*ranges, name="a", ecosystem="npm", **more):
    """OSV's copy of GHSA-1, with ranges as lists of events."""
    affected = [{"package": {"ecosystem": ecosystem, "name": name}, "ranges": [{"events": each} for each in ranges]}]
    return {"id": "GHSA-1", "database_specific": {"github_reviewed": True}, "affected": affected} | more


def events(low, fixed, kind="fixed"):
    return [{"introduced": low}, {kind: fixed}]


class Reviewed(ProjectTest):
    """GitHub's review settles what a project wrote unclearly, and nothing else."""

    def ask(self, version, spec, fixed, advisory):
        self.sources["o/a"] = [feed_advisory("GHSA-1", spec, fixed=fixed)]
        self.sources["GHSA-1"] = advisory
        depbook.feed.cache_clear()
        return self.run_command("advisories", f"npm:a@{version}")

    def setUp(self):
        super().setUp()
        self.decide()
        depbook.write(self.ours(), BOOK)

    def test_unclear_advisories(self):
        for version, spec, fixed, ranges in [
            (
                "17.13.9",
                ">=17.1.1 <17.13.9 || >=18.0.0 <18.3.1",
                "18.3.1",
                [("17.1.1", "17.13.9"), ("18.0.0", "18.3.1")],
            ),
            (
                "17.13.9",
                "<17.13.4 || >=18.0.0 <18.2.1",
                ">=17.13.4 <18.0.0 || >=18.2.1",
                [("0", "17.13.4"), ("18.0.0", "18.2.1")],
            ),
            ("3.6.1", "<= 3.3.3", "", [("0", "3.4.0")]),
            ("0.16.8", "<= 0.16.7", "", [("0", "0.16.8")]),
            ("7.4.6", ">= 6.1.2", "", [("0", "7.4.6"), ("8.0.0", "8.3.0")]),
            (
                "4.1.142.Final",
                "<= 4.2.7.Final, <= 4.1.128.Final",
                ">= 4.2.8.Final, >) 4.1.129.Final",
                [("0", "4.1.129.Final"), ("4.2.0.Alpha1", "4.2.8.Final")],
            ),
            ("2.48", "<=2.33, <=3.0.1", "2.34, 3.0.2", [("2.28", "2.34"), ("3.0.0", "3.0.2")]),
            ("16.3.8", ">= 16.0.0", "16.3.?", [("16.0.0", "16.3.8")]),
            ("7.30.5", "7.23.0 < 7.28.0; < 8.2.0", "7.28.0; 8.2.0", [("7.23.0", "7.28.0"), ("8.0.0", "8.2.0")]),
        ]:
            with self.subTest(f"{version} in {spec}"):
                self.assertIsNot(depbook.is_affected(version, spec, fixed), False)
                code, output = self.ask(version, spec, fixed, reviewed(*(events(*each) for each in ranges)))
                self.assertEqual(code, depbook.OK, output)
                self.assertIn("GHSA-1 [NOT AFFECTED, by GitHub's review]", output)
                self.assertIn("npm/a@" + version + ": none", output)
                self.assertIn(f"GitHub's review says >= {ranges[0][0]}, < {ranges[0][1]}", output)

    def test_what_the_project_says_clearly_stays(self):
        for version, spec, fixed, ranges in [
            ("11.14.2", "<= 11.15.0", "11.15.0", [("0", "11.14.1")]),
            ("11.15.0", "<= 11.15.0", "", [("0", "11.14.1")]),
            ("3.15.3", ">=3.0.0 <3.15.4", ">=3.15.4", [("3.0.0", "3.15.3")]),
            ("5.5.9", ">= 5.5.7, < 6.0.1", "6.0.1", [("5.5.7", "5.5.8"), ("6.0.0", "6.0.1")]),
            ("0.33.0", ">=0.28.0", ">=1.18.0", [("0.28.0", "0.33.0"), ("1.0.0", "1.18.0")]),
            ("16.0.8", ">= 13.3, >= 16", "14.2.35, 16.0.10", [("13.3", "14.2.35"), ("16.0.9", "16.0.10")]),
            ("2.0.0", "< 1.5, and 3.1 too", "", [("0", "1.5")]),  # 3.1 is news to the review
        ]:
            with self.subTest(f"{version} in {spec}"):
                code, output = self.ask(version, spec, fixed, reviewed(*(events(*each) for each in ranges)))
                self.assertNotEqual(code, depbook.OK, output)
                self.assertNotIn("by GitHub's review", output)

    def test_what_clears_nothing(self):
        good = events("0", "3.4.0")
        self.assertEqual(self.ask("3.6.1", "<= 3.3.3", "", reviewed(good))[0], depbook.OK)
        for why, advisory in {
            "not reviewed": reviewed(good, database_specific={"github_reviewed": False}),
            "nobody says": reviewed(good, database_specific=None),
            "withdrawn": reviewed(good, withdrawn="2026-01-01T00:00:00Z"),
            "another package": reviewed(good, name="b"),
            "another ecosystem": reviewed(good, ecosystem="PyPI"),
            "the last one tried": reviewed(events("0", "3.3.3", "last_affected")),
            "no end": reviewed(good, [{"introduced": "3.5.0"}]),
            "an end without a start": reviewed([{"fixed": "3.4.0"}]),
            "inside": reviewed(good, events("3.5.0", "3.7.0")),
            "no fix reached": reviewed(events("4.0.0", "4.1.0")),
            "no order": reviewed(good, events("3.6.1-rc1", "3.6.1-rc2")),
            "only commits": reviewed()
            | {
                "affected": [
                    {"package": {"ecosystem": "npm", "name": "a"}, "ranges": [{"type": "GIT", "events": good}]}
                ]
            },
            "listed by itself": reviewed()
            | {
                "affected": [
                    {"package": {"ecosystem": "npm", "name": "a"}, "ranges": [{"events": good}], "versions": ["3.6.1"]}
                ]
            },
            "nothing": reviewed() | {"affected": []},
        }.items():
            with self.subTest(why):
                code, output = self.ask("3.6.1", "<= 3.3.3", "", advisory)
                self.assertEqual(code, depbook.UNSURE, output)
                self.assertNotIn("by GitHub's review", output)
        code, output = self.ask("3.6.1", "<= 3.3.3", "", OSError("timed out"))
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("no reviewed copy of GHSA-1 read (timed out)", output)
        del self.sources["GHSA-1"]
        code, output = self.run_command("advisories", "npm:a@3.6.1")
        self.assertEqual(code, depbook.UNSURE)
        self.assertNotIn("no reviewed copy", output)

    def test_what_osv_lists_is_never_cleared(self):
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1")]
        self.assertEqual(self.ask("3.6.1", "<= 3.3.3", "", reviewed(events("0", "3.4.0")))[0], depbook.NO)

    def test_an_old_accept_can_go(self):
        self.run_command("accept", "npm:a", "GHSA-1", "false alarm")
        output = self.ask("3.6.1", "<= 3.3.3", "", reviewed(events("0", "3.4.0")))[1]
        self.assertIn("GHSA-1 is accepted, but doesn't affect 3.6.1", output)


class Actions(ProjectTest):
    """OSV's list of GitHub Actions, which can't be asked about a version."""

    def setUp(self):
        super().setUp()
        self.repository = {"full_name": "O/a"}
        self.sources["action.yml"] = None  # it has one
        by_commit = mock.patch.object(depbook, "osv_commit_reports", lambda *_: [])
        by_commit.start()
        self.addCleanup(by_commit.stop)

    def listed(self, *events, name="O/a", **more):
        ranges = [{"type": "ECOSYSTEM", "events": list(events)}] if events else []
        package = {"ecosystem": depbook.ACTIONS, "name": name}
        return osv_advisory("GHSA-1") | {"affected": [{"package": package, "ranges": ranges} | more]}

    def ask(self, version, expected):
        depbook.feed.cache_clear()
        code, output = self.run_command("advisories", f"github:o/a@{version}")
        self.assertEqual(code, expected, output)
        return output

    def test_an_action_without_advisories_is_clean(self):
        self.assertIn("none (asked: api.osv.dev)", self.ask("v1.4.1", depbook.OK))
        packages = [body["package"] for _, body in self.asked if body and "package" in body]
        self.assertIn({"ecosystem": "GitHub Actions", "name": "O/a"}, packages)  # as GitHub writes it
        self.assertNotIn("version", str([body for _, body in self.asked if body]))
        self.sources["action.yml"] = OSError("offline")
        self.ask("v1.4.1", depbook.UNSURE)
        del self.sources["action.yml"]  # not an action: nobody reviews it there
        self.assertIn("may not know this repository", self.ask("v1.4.1", depbook.UNSURE))

    def test_versions_are_compared_here(self):
        self.sources["https://api.osv.dev"] = [self.listed({"introduced": "0"}, {"fixed": "46.0.1"})]
        self.ask("v45.0.7", depbook.NO)
        self.ask("v46.0.1", depbook.OK)
        self.ask("d" * 40, depbook.UNSURE)  # which version that is, nobody says

    def test_a_moving_tag(self):
        self.sources["https://api.osv.dev"] = [self.listed({"introduced": "4.0.0"}, {"fixed": "4.1.3"})]
        for version, expected in {
            "v3": depbook.OK,
            "v4": depbook.UNSURE,
            "v4.0": depbook.NO,
            "v4.1": depbook.UNSURE,
            "v4.2": depbook.OK,
            "v5": depbook.OK,
        }.items():
            self.ask(version, expected)

    def test_a_hole_in_the_middle_of_what_a_tag_may_mean(self):
        self.sources["https://api.osv.dev"] = [self.listed({"introduced": "3.26.11"}, {"fixed": "3.28.3"})]
        self.ask("v3", depbook.UNSURE)
        self.ask("v3.27", depbook.NO)
        self.ask("v4", depbook.OK)

    def test_a_comment_beside_a_commit_proves_nothing(self):
        self.sources["https://api.osv.dev"] = [self.listed({"introduced": "0"}, {"fixed": "1.4.1"})]
        self.decide(name="github/o/a")
        for commit, expected in {"c" * 40: depbook.OK, "e" * 40: depbook.UNSURE}.items():  # the tag is at c
            depbook.write(
                self.project.parent / ".github/workflows/ci.yml", f"steps:\n  - uses: o/a@{commit} # v1.4.1\n"
            )
            depbook.feed.cache_clear()
            code, output = self.run_command("advisories", "--used")
            self.assertEqual(code, expected, output)
        self.assertIn("its commit eeeeeeeeeeee isn't the tag v1.4.1", output)

    def test_a_range_without_a_fix(self):
        ended = {"database_specific": {"last_known_affected_version_range": "< 3.0.0"}}
        self.sources["https://api.osv.dev"] = [self.listed({"introduced": "2.26.11"}, **ended)]
        self.ask("v2.27.0", depbook.NO)
        self.ask("v3.28.3", depbook.OK)
        self.sources["https://api.osv.dev"] = [self.listed({"introduced": "2.26.11"})]
        self.ask("v3.28.3", depbook.NO)
        self.sources["https://api.osv.dev"] = [self.listed({"introduced": "0"}, {"last_affected": "1.1.0"})]
        self.ask("v1.1.0", depbook.NO)
        self.ask("v1.2.0", depbook.UNSURE)
        self.sources["https://api.osv.dev"] = [self.listed(versions=["1"])]  # the tag v1 was moved
        self.ask("v1.3.0", depbook.UNSURE)

    def test_another_packages_line_does_not_count(self):
        self.sources["https://api.osv.dev"] = [self.listed({"introduced": "0"}, name="o/b")]
        self.ask("v1.4.1", depbook.OK)


class Whole(ProjectTest):
    """--used and its relatives."""

    def lock(self, folder="", **versions):
        packages = {f"node_modules/{name}": {"version": version} for name, version in versions.items()}
        depbook.write(self.project.parent / folder / "package-lock.json", json.dumps({"packages": packages}))

    def says(self, code, text, *arguments):
        actual, output = self.run_command("advisories", *arguments)
        self.assertIn(text, output)
        self.assertEqual(actual, code, output)
        return output

    def cache(self, group, artifact, version, pom="<project/>"):
        folder = self.root / "gradle/caches/modules-2/files-2.1" / group / artifact / version / "0a1b"
        depbook.write(folder / f"{artifact}-{version}.pom", pom)

    def names_asked(self):
        return str(self.asked)

    def test_only_one_place(self):
        self.lock("docs", a="1.4.1")
        self.lock("web", b="1.4.1")
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1")]
        self.says(depbook.NO, "npm/a@1.4.1: 1", "--used")
        self.says(depbook.NO, "npm/a@1.4.1: 1", "--used", "--in", "docs/package-lock.json")
        self.says(depbook.OK, "1 versions in use", "--used", "--in", "web")
        self.says(depbook.UNSURE, "write both", "--in", "web")
        depbook.write(self.project.parent / "empty/readme.txt", "")
        self.says(depbook.UNSURE, "nothing was asked", "--used", "--in", "empty")  # never clean by accident

    def test_a_list(self):
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1")]
        listed = self.root / "list.txt"
        depbook.write(listed, "# resolved elsewhere\n\nnpm:a@1.4.1\nnpm:b@2.0.0\n")
        self.says(depbook.NO, "npm/a@1.4.1: 1", "--from", str(listed))
        with mock.patch("sys.stdin", io.StringIO("npm:b@2.0.0\n")):
            self.says(depbook.OK, "1 versions in use", "--from", "-")
        depbook.write(listed, "npm:a\n")
        self.assertEqual(self.run_command("advisories", "--from", str(listed))[0], depbook.UNSURE)
        self.says(depbook.UNSURE, "Can't read", "--from", str(self.root / "gone.txt"))
        depbook.write(listed, "")
        self.says(depbook.UNSURE, "nothing was asked", "--from", str(listed))
        self.says(depbook.UNSURE, "leave the packages out", "--from", str(listed), "npm:a@1.4.1")

    def test_gradles_cache(self):
        self.says(depbook.UNSURE, "Gradle has no cache", "--gradle-cache")
        self.cache("g", "x", "1.0", "<project><url>https://github.com/o/b</url></project>")
        self.sources["o/b/security-advisories"] = [feed_advisory("GHSA-1", "< 1.6", name="g:x")]
        self.says(depbook.NO, "maven/g/x@1.0: 1", "--gradle-cache")
        self.assertNotIn("x-1.0.pom", self.names_asked())  # its POM was there already

    def test_gradles_cache_knows_versions_the_files_leave_out(self):
        self.cache("g", "x", "1.0")
        depbook.write(self.project.parent / "build.gradle", "dependencies { implementation 'g:x' }\n")
        depbook.write(self.project.parent / "gradle/wrapper/gradle-wrapper.properties", "")
        self.assertIn("nothing says which version", self.run_command("advisories", "--used", "--no-gradle")[1])
        output = self.run_command("advisories", "--used", "--gradle-cache")[1]
        self.assertNotIn("nothing says which version is used (build.gradle)", output)
        self.assertNotIn("no lock file", output)

    def test_since(self):
        self.lock(a="1.4.1")
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1")]  # published on 2026-01-01
        self.says(depbook.NO, "GHSA-1", "--used", "--since", "2026-01-01")
        self.assertNotIn("GHSA-1", self.says(depbook.OK, "since 2026-01-02", "--used", "--since", "2026-01-02"))
        self.says(depbook.OK, "none published since", "npm:a@1.4.1", "--since", "2026-01-02")
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1") | {"published": None}]
        self.says(depbook.NO, "GHSA-1", "--used", "--since", "2026-01-02")
        self.sources["https://api.osv.dev"] = OSError("offline")
        self.says(depbook.UNSURE, "no answer", "--used", "--since", "2026-01-02")
        self.says(depbook.UNSURE, "Not a date", "--used", "--since", "soon")

    def test_speed_is_set_from_outside(self):
        self.lock(a="1.4.1", b="1.4.1")
        for number in ("", "1", "64"):
            with mock.patch.dict(os.environ, {"DEPBOOK_PARALLEL": number}):
                self.says(depbook.OK, "2 versions in use", "--used")
        for number in ("0", "65", "-1", "many"):
            with mock.patch.dict(os.environ, {"DEPBOOK_PARALLEL": number}):
                self.says(depbook.UNSURE, "DEPBOOK_PARALLEL takes a number from 1 to 64", "--used")
        with mock.patch.dict(os.environ, {"DEPBOOK_CACHE_MINUTES": "soon"}), self.assertRaises(depbook.DepbookError):
            depbook.fetch_if_changed(depbook.feed_address("o/a"))

    def test_what_fits_into_the_limit_is_read(self):
        names = ("b", "c", "d", "e")
        self.lock(**dict.fromkeys(names, "1.4.1"))
        self.sources = {f"npmjs.org/{name}/1.4.1": {"repository": f"o/{name}"} for name in names} | self.sources
        for name in names:
            self.sources[f"o/{name}/security-advisories"] = [feed_advisory("GHSA-1", "< 1.6", name=name)]
        with mock.patch.dict(depbook.GITHUB, {"left": 1, "until": time.time() + 60}):
            output = self.says(depbook.NO, "2 of 4 projects' own feeds weren't read", "--used")
        self.assertIn("npm/b@1.4.1: 1", output)  # one call told the limit, one more was left
        self.assertIn("npm/c@1.4.1: 1", output)
        self.assertNotIn("npm/d", output)  # nor is it said that nobody knows its repository

    def test_what_only_warns(self):
        self.lock(a="1.4.1")
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1")]
        self.run_command("config", "warn_only=affected")
        self.says(depbook.OK, "WARNING affected: a version in use has an advisory", "--used")
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            self.says(depbook.OK, "::warning::affected", "npm:a@1.4.1")
        self.assertEqual(self.run_command("check", "npm:a@1.4.1")[0], depbook.NO)
        self.sources["https://api.osv.dev"] = OSError("offline")
        self.says(depbook.UNSURE, "no answer", "--used")
        self.run_command("config", "warn_only=no-answer")
        self.says(depbook.OK, "WARNING no-answer", "--used")
        depbook.write(self.project.parent / "web/package.json", '{"dependencies": {"b": "^1.0.0"}}')
        self.says(depbook.UNSURE, "WARNING no-answer", "--used")  # what isn't named still fails
        depbook.write(self.project / "config.toml", 'warn_only = ["all"]\n')
        self.says(depbook.UNSURE, "warn_only takes affected, stale,", "--used")

    def test_a_reminder_that_only_warns(self):
        self.decide()
        self.run_command("remind", "npm:a", "2026-01-01", "look")
        self.assertEqual(self.run_command("stale")[0], depbook.NO)
        self.run_command("config", "warn_only=stale")
        code, output = self.run_command("stale")
        self.assertEqual(code, depbook.OK)
        self.assertIn("WARNING stale", output)

    def test_a_misspelled_name_in_a_list_is_not_clean(self):
        listed = self.root / "list.txt"
        depbook.write(listed, "npm:lodahs@4.17.20\n")
        self.sources = {"https://api.osv.dev": []}
        self.says(depbook.UNSURE, "no registry has 4.17.20", "--from", str(listed))
        self.lock(lodahs="4.17.20")  # somebody installed it
        self.sources["registry.npmjs.org"] = {}
        self.says(depbook.OK, "1 versions in use", "--used", "--from", str(listed))

    def test_each_folder_needs_its_lock_file(self):
        self.lock("a", b="1.4.1")
        depbook.write(self.project.parent / "web/package.json", '{"dependencies": {"b": "1.4.1"}}')
        self.says(depbook.UNSURE, "npm: no lock file for web, so", "--used")
        self.lock("web", b="1.4.1")
        self.says(depbook.OK, "versions in use", "--used")

    def test_an_odd_answer_stops_nobody_else(self):
        self.lock(a="1.4.1", b="1.4.1")
        self.sources = {
            "npmjs.org/a/1.4.1": {"repository": ["o/a"]},
            "npmjs.org/b/1.4.1": {"repository": {"url": 7}},
        } | self.sources
        self.says(depbook.OK, "2 versions in use", "--used")
        self.sources["npmjs.org/b/1.4.1"] = {"repository": "o/b"}
        odd = feed_advisory("GHSA-1", "< 1.6", name="b") | {"vulnerabilities": 7}
        self.sources["o/b/security-advisories"] = [odd]
        self.says(depbook.UNSURE, "2 versions in use", "--used")
        self.assertIsNone(depbook.number("9" * 5000))

    def test_outside_text_commands_nobody(self):
        self.lock(a="1.4.1")
        evil = "x\n::stop-commands::zz\r##[error]y\x1b[2J"
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1") | {"summary": evil}]
        output = self.says(depbook.NO, "GHSA-1", "--used")
        self.assertNotRegex(output, r"(?m)^\s*::|##\[|\x1b|\r")
        self.assertEqual(depbook.harmless_text("  ::error::x"), "  : :error::x")

    def test_a_malicious_release_is_marked(self):
        self.lock(a="1.4.1")
        self.sources["https://api.osv.dev"] = [osv_advisory("MAL-2026-1")]
        self.says(depbook.NO, "MAL-2026-1 [MALWARE]", "--used")

    def test_what_is_less_severe_does_not_count(self):
        self.lock(a="1.4.1")
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1")]  # medium
        self.run_command("config", "min_severity=high")
        self.says(depbook.OK, "GHSA-1 [below high]", "--used")
        self.run_command("config", "min_severity=medium")
        self.says(depbook.NO, "GHSA-1", "--used")
        self.run_command("config", "min_severity=high")
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1") | {"database_specific": {}}]
        self.says(depbook.NO, "severity unknown", "--used")
        depbook.write(self.project / "config.toml", 'min_severity = "hgih"\n')
        self.says(depbook.UNSURE, "min_severity takes one of", "--used")

    def test_private_packages_are_named_to_nobody(self):
        self.run_command("config", "private=npm:@x/*", "private=npm:ours")
        self.decide(DECISION, "npm/ours")
        packages = {"node_modules/@x/secret": {"version": "1.0.0"}, "node_modules/ours": {"version": "1.4.1"}}
        lock = {"packages": packages | {"node_modules/b": {"version": "1.4.1"}}}
        depbook.write(self.project.parent / "package-lock.json", json.dumps(lock))
        self.says(depbook.OK, "nobody was asked about: npm/@x/secret, npm/ours", "--used")
        self.says(depbook.UNSURE, "private here", "npm:ours@1.4.1")
        code, output = self.run_command("check", "npm:ours@1.4.1")
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("Private here", output)
        self.assertNotIn("secret", self.names_asked())
        self.assertNotIn("ours", self.names_asked())
        self.assertTrue(depbook.is_private("github/acme/x", {"private": ["github:Acme/*"]}))
        self.asked.clear()
        depbook.write(self.project / "config.toml", 'private = ["npm:our*"]\n')
        self.says(depbook.UNSURE, "a * needs an owner", "--used")
        self.assertEqual(self.asked, [])


class Connection:
    """Stands in for http.client.HTTPSConnection."""

    opened: list = []
    script: list = []  # what each request gets: an exception, or (status, body)

    def __init__(self, host, **_):
        Connection.opened.append(host)

    def request(self, *_):
        self.answer = Connection.script.pop(0)
        if isinstance(self.answer, Exception):
            raise self.answer

    def getresponse(self):
        status, body = self.answer
        return mock.Mock(status=status, reason="", headers={}, read=lambda: body)

    def close(self):
        pass


class Kept(unittest.TestCase):
    """What is kept between runs, and GitHub's limit."""

    url = depbook.GITHUB_API + "repos/o/a/security-advisories?per_page=100"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder, self.asked, self.answers = Path(folder.name), [], []
        for patch in (
            mock.patch.dict(os.environ, {"DEPBOOK_CACHE": folder.name, "DEPBOOK_CACHE_MINUTES": "0"}),
            mock.patch.dict(depbook.GITHUB, {"left": None, "until": 0.0}),
            mock.patch.object(depbook, "ask", self.ask),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def ask(self, url, data, headers, method):
        self.asked.append(headers.get("If-None-Match"))
        code, body, answered = self.answers.pop(0)
        if code != 200:
            raise urllib.error.HTTPError(url, code, "", answered, io.BytesIO())
        return body, answered

    def test_within_the_hour_nobody_is_asked(self):
        self.answers = [(200, b"[1]", {"ETag": '"x"'}), (304, b"", {})]
        with mock.patch.dict(os.environ, {"DEPBOOK_CACHE_MINUTES": ""}):
            self.assertEqual([depbook.fetch_if_changed(self.url)[0] for _ in range(3)], [[1]] * 3)
            self.assertEqual(len(self.asked), 1)
            later = time.time() + 3700
            with mock.patch.object(depbook.time, "time", lambda: later):
                self.assertEqual([depbook.fetch_if_changed(self.url)[0] for _ in range(3)], [[1]] * 3)
        self.assertEqual(len(self.asked), 2)  # and a 304 begins another hour

    def test_an_answer_from_the_future_is_asked_about_again(self):
        self.answers = [(200, b"[1]", {"ETag": '"x"'}), (200, b"[2]", {"ETag": '"y"'})]
        ahead = time.time() + 9999
        with mock.patch.object(depbook.time, "time", lambda: ahead):
            depbook.fetch_if_changed(self.url)
        self.assertEqual(depbook.fetch_if_changed(self.url)[0], [2])

    def test_then_a_feed_is_asked_about_again(self):
        self.answers = [
            (200, b"[1]", {"ETag": '"x"', "Link": "next"}),
            (304, b"", {}),
            (200, b"[2]", {"ETag": '"y"'}),
            (304, b"", {}),
        ]
        found = [depbook.fetch_if_changed(self.url) for _ in range(4)]
        self.assertEqual([answer for answer, _ in found], [[1], [1], [2], [2]])
        self.assertEqual(found[1][1]["Link"], "next")
        self.assertEqual(self.asked, [None, '"x"', '"x"', '"y"'])

    def test_a_broken_file_is_asked_about_again(self):
        self.answers = [(200, b"[1]", {"ETag": '"x"'}), (200, b"[1]", {"ETag": '"x"'})]
        depbook.fetch_if_changed(self.url)
        for file in self.folder.iterdir():
            file.write_text('{"etag": "', encoding="utf-8")
        self.assertEqual(depbook.fetch_if_changed(self.url)[0], [1])
        self.assertEqual(self.asked, [None, None])

    def test_what_is_kept_never_hides_a_failure(self):
        self.answers = [(200, b"[1]", {"ETag": '"x"'}), (500, b"", {})]
        depbook.fetch_if_changed(self.url)
        with self.assertRaises(OSError):
            depbook.fetch_if_changed(self.url)

    def test_the_limit_ends_the_questions(self):
        used_up = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(time.time()) + 60)}
        self.answers = [(403, b"", used_up), (200, b"1", {})]
        with self.assertRaises(OSError):
            depbook.fetch(self.url)
        with self.assertRaisesRegex(OSError, "no more calls until"):
            depbook.fetch(self.url)
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(depbook.fetch("https://registry.npmjs.org/a")[0], 1)  # others still answer


class Connections(unittest.TestCase):
    def setUp(self):
        Connection.opened, Connection.script = [], []
        self.urllib = mock.MagicMock()
        self.urllib.return_value.open.return_value.__enter__.return_value.read.return_value = b'"urllib"'
        for patch in (
            mock.patch.object(depbook, "KEPT", mock.Mock(spec=[])),
            mock.patch.object(depbook, "tls", lambda: object()),
            mock.patch.object(depbook.http.client, "HTTPSConnection", Connection),
            mock.patch("urllib.request.build_opener", self.urllib),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def test_one_connection_serves_a_host(self):
        Connection.script = [(200, b"1"), (200, b"2"), (200, b"3")]
        answers = [depbook.fetch(url)[0] for url in ("https://x/1", "https://x/2", "https://y/1")]
        self.assertEqual(answers, [1, 2, 3])
        self.assertEqual(Connection.opened, ["x", "y"])

    def test_an_error_keeps_its_code(self):
        Connection.script = [(404, b""), (200, b"1")]
        with self.assertRaises(urllib.error.HTTPError) as caught:
            depbook.fetch("https://x/1")
        self.assertTrue(depbook.is_missing(caught.exception))
        self.assertEqual(depbook.fetch("https://x/2")[0], 1)
        self.urllib.assert_not_called()

    def test_urllib_takes_over(self):
        for trouble in ((301, b""), http.client.RemoteDisconnected("closed"), ConnectionResetError()):
            Connection.script = [trouble]
            self.assertEqual(depbook.fetch("https://x/1")[0], "urllib")
        with mock.patch.object(depbook, "tls", lambda: None):  # behind a proxy
            self.assertEqual(depbook.fetch("https://x/1")[0], "urllib")

    def test_a_redirect_takes_the_token_to_no_other_host(self):
        for target, keeps in {"https://api.github.com/2": True, "https://evil.example/": False}.items():
            request = urllib.request.Request("https://api.github.com/1", headers={"Authorization": "Bearer x"})
            message = http.client.HTTPMessage()
            following = depbook.SameHost().redirect_request(request, None, 301, "", message, target)
            self.assertEqual(following.has_header("Authorization"), keeps, target)

    def test_a_redirect_behind_a_proxy_keeps_the_token(self):
        for start, target, keeps in (
            ("https://api.github.com/repos/o/old", "https://api.github.com/repositories/1", True),
            ("https://api.github.com/repos/o/old", "https://evil.example/", False),
            ("https://api.github.com/repos/o/old", "https://proxy.example:3128/", False),
            ("https://api.github.com/repos/o/old", "http://api.github.com/repositories/1", False),
        ):
            request = urllib.request.Request(start, headers={"Authorization": "Bearer x"})
            request.set_proxy("proxy.example:3128", "http")  # from now on request.host is the proxy
            following = depbook.SameHost().redirect_request(request, None, 301, "", {}, target)
            self.assertEqual(following.has_header("Authorization"), keeps, target)

    def test_a_timeout_is_not_waited_for_twice(self):
        Connection.script = [TimeoutError()]
        with self.assertRaises(OSError):
            depbook.fetch("https://x/1")
        self.urllib.assert_not_called()
