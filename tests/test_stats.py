# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""stats: the whole project in numbers, offline."""

import json
from unittest import mock

import depbook
from tests.support import DECISION, TODAY, ProjectTest, ago, osv_advisory

LOCK = {"packages": {"node_modules/a": {"version": "1.4.1"}, "node_modules/b": {"version": "2.0.0"}}}


class Stats(ProjectTest):
    def file(self, name, text):
        depbook.write(self.project.parent / name, text if isinstance(text, str) else json.dumps(text))

    def stats(self, *more, code=depbook.OK):
        """Runs it without a network: any question would fail the test."""
        with (
            mock.patch.object(depbook, "fetch", side_effect=AssertionError("asked")),
            mock.patch.object(depbook, "run_gradle", side_effect=AssertionError("ran")),
        ):
            found, output = self.run_command("stats", *more)
        self.assertEqual(found, code, output)
        return output

    def shows(self, row, output):
        """Compares the words of a line, whatever the width of its columns."""
        self.assertIn(row, [" ".join(line.split()) for line in output.splitlines()])

    def told(self, *more, code=depbook.OK):
        return json.loads(self.stats("--output", "json", *more, code=code))

    def test_direct_and_transitive(self):
        self.decide()
        self.decide(DECISION.replace("approved", "rejected"), "npm/b")
        self.file("package.json", {"dependencies": {"a": "^1.4.0", "c": "1.0.0"}})
        self.file("package-lock.json", LOCK)
        output = self.stats()
        for row in (
            "Packages decided direct transitive",
            "npm 2 2 1",
            "total 2 2 1",
            "rejected 1",
            "build 2",
            "direct, approved 1",
            "direct, not approved 1",
            "transitive, rejected here 1",
            "not asked on this machine yet: advisories --used",
            "no trust analysis 1",
            "due reminders 0",
        ):
            self.shows(row, output)
        self.assertIsNone(self.told()["advisories"])

    def test_what_nobody_knows_is_not_zero(self):
        self.file("package.json", {"dependencies": {"a": "^1.4.0"}})
        self.shows("npm 0 1 ?", self.stats())
        self.assertIsNone(self.told()["in_use"]["npm"]["transitive"])
        self.file("web/package.json", {"dependencies": {"a": "^1.4.0"}})
        self.file("web/package-lock.json", LOCK)
        self.shows("total 0 1 1+", self.stats())

    def test_empty_project_and_unread_file(self):
        self.shows("total 0 0 0", self.stats())
        self.file("package-lock.json", "{")
        self.shows("unread 1", self.stats())

    def test_open_advisories_are_those_of_the_last_full_run(self):
        self.decide()
        self.file("package.json", {"dependencies": {"b": "2.0.0"}})
        self.file("package-lock.json", LOCK)
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1")]
        self.run_command("advisories", "--used", "--in", "package-lock.json")
        self.run_command("advisories", "--used", "npm:a")
        self.run_command("advisories", "--used", "--since", "2026-01-01")
        self.assertIn("not asked", self.stats())  # those saw only a part
        self.run_command("advisories", "--used")
        output = self.stats()
        for row in (
            f"Advisories, as of {TODAY}",
            "answered 0",
            "open, direct 0",
            "open, copied 0",
            "open, transitive 1",
            "medium 1",
            "high 0",
        ):
            self.shows(row, output)
        self.file("package.json", {"dependencies": {"a": "^1.4.0"}})
        self.run_command("advisories", "--used")
        self.shows("open, direct 1", self.stats())
        self.sources["https://api.osv.dev"] = OSError("down")
        self.run_command("advisories", "--used")
        self.assertIn("Not everything was answered: no-answer", self.stats())

    def totals(self, *packages):
        """Keeps the totals of a run that found these: (package, advisory, severity, runtime)."""
        told = [
            {"package": package, "advisories": [{"id": name, "severity": severity, "counts": True}], "runtime": runtime}
            for package, name, severity, runtime in packages
        ]
        count = len({each[1] for each in packages})
        result = {"packages": told, "tally": {"advisories": count, "answered": 0, "open": count}}
        usage = depbook.read_usage(self.project, depbook.load_config(self.project))
        depbook.keep_totals(self.project, usage, {("npm/copy", "1.0")}, result, set())

    def test_copies_and_severities(self):
        self.file("package.json", {"dependencies": {"a": "^1.4.0"}})
        self.totals(
            ("npm:a", "GHSA-1", "low", True),
            ("npm:copy", "GHSA-1", "high", None),  # the same one: counted once, as the worst that was said
            ("npm:copy", "GHSA-2", "critical", False),
            ("npm:b", "GHSA-3", "unknown", None),
            ("npm:b", "GHSA-3", "unknown", False),
        )
        output = self.stats()
        for row in (
            "open, direct 1",
            "open, copied 1",
            "open, transitive 1",
            "critical 1",
            "high 1",
            "low 0",
            "unknown 1",
            "runtime, high or critical 1",
            "runtime, lower or unknown 0",
            "not at runtime 1",
            "not known 1",
        ):
            self.shows(row, output)
        self.shows(f"project (here) 0 1 ? 1 3 2+ {TODAY} 0 0", self.stats("--all"))

    def test_totals_of_older_versions(self):
        """0.10.0 kept neither severities nor uses."""
        tally = {"advisories": 1, "answered": 0, "open": 1, "open_direct": 1, "open_transitive": 0}
        depbook.remember(
            depbook.last_run(self.project), {"asked": "2026-12-30", "advisories": tally, "gaps": [], "in_use": {}}
        )
        output = self.stats()
        self.shows("open, direct 1", output)
        self.assertEqual(output.count("not known yet: advisories --used"), 2)

    def test_a_proposal_needs_attention_once_it_waits_too_long(self):
        proposed = DECISION.replace("approved", "proposed")
        self.decide(proposed.replace("2026-12-26", ago(3).isoformat()))
        self.shows("proposed 1", self.stats())
        self.shows("waiting over 14 days 0", self.stats())
        depbook.write(self.project / "config.toml", 'group = "work"\nproposed_days = 2\n')
        self.shows("waiting over 2 days 1", self.stats())

    def test_versions_unknown_are_no_unread_files(self):
        self.file("package.json", {"dependencies": {"a": "1.4.1"}})  # without a lock file
        self.run_command("advisories", "--used")
        output = self.stats()
        self.shows("unread 0", output)
        self.assertRegex(output, "Not everything was answered: .*versions unknown")
        self.assertIn("unread", self.told()["advisories"]["gaps"])  # a script finds the same name as before

    def test_all_projects(self):
        self.file("package.json", {"dependencies": {"a": "^1.4.0"}})
        other = self.root / "other"
        depbook.write(other / ".depbook/config.toml", 'group = "work"\n')
        depbook.save_repos({"other": other})
        output = self.stats("--all")
        self.shows("project (here) 0 1 ? 1 ? ? never 0 0", output)
        self.shows("other 0 0 0 0 ? ? never 0 0", output)
        depbook.save_repos({"project": self.project.parent, "gone": self.root / "gone"})
        told = self.told("--all", code=depbook.UNSURE)
        self.assertEqual([each["name"] for each in told["projects"]], ["project", "gone"])
        self.assertIn("no .depbook folder", told["projects"][1]["error"])
