# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""What a scheduled run needs: only what is open, and a word before or after an acceptance has had its day."""

import json
import os
import urllib.error
from unittest import mock

import depbook
from tests.support import DECISION, ProjectTest, ago, osv_advisory


class Open(ProjectTest):
    def setUp(self):
        super().setUp()
        self.file("package.json", {"dependencies": {"a": "1.4.1"}})
        self.file("package-lock.json", {"packages": {"node_modules/a": {"version": "1.4.1"}}})
        self.decide()
        depbook.write(self.ours(), '+++\nrepository = "https://github.com/o/a"\nreviewed = "1.4.1"\n+++\n')

    def file(self, name, content):
        depbook.write(self.project.parent / name, json.dumps(content))

    def told(self, *arguments):
        output = self.run_command(*arguments, "--output", "json")[1]
        return json.loads(output[output.index("{") :])

    def used(self, *arguments):
        return self.run_command("advisories", "--used", "--open", *arguments)

    def test_one_line_on_a_good_day(self):
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1")]
        self.run_command("accept", "npm:a", "GHSA-1", "never called")
        code, output = self.used()
        self.assertEqual(code, depbook.OK, output)
        self.assertEqual(output, "Nothing open (1 versions, 1 advisories answered)\n")
        self.assertIn("[accepted]", self.run_command("advisories", "--used")[1])
        self.assertEqual(self.run_command("advisories", "npm:a@1.4.1", "--open"), (depbook.OK, output))

    def test_only_what_is_open(self):
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1"), osv_advisory("GHSA-2")]
        self.run_command("accept", "npm:a", "GHSA-1", "never called")
        code, output = self.used()
        self.assertEqual(code, depbook.NO)
        self.assertIn("Open for npm/a@1.4.1: 1 of 2", output)
        self.assertIn("used in: package-lock.json", output)
        self.assertIn("GHSA-2", output)
        self.assertNotIn("GHSA-1", output)
        self.assertIn("Open: 1 of 2 advisories", output)
        told = self.told("advisories", "--used", "--open")
        self.assertEqual(len(told["packages"][0]["advisories"]), 2)  # a script goes by "counts"

    def test_what_nobody_could_say_is_open(self):
        self.sources["https://api.osv.dev"] = urllib.error.URLError("down")
        code, output = self.used()
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("no answer", output)
        self.assertNotIn("Nothing open", output)

    def test_no_source_is_a_number_once_the_project_only_warns(self):
        depbook.write(self.project.parent / "Dockerfile", "FROM alpine:3.20\n")
        code, output = self.used()
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("Open for docker/alpine@3.20", output)
        self.run_command("config", "warn_only=no-source")
        code, output = self.used()
        self.assertEqual(code, depbook.OK)
        self.assertEqual(output, "Nothing open (2 versions, 0 advisories answered, 1 without a source)\n")
        self.assertIn("WARNING no-source", self.run_command("advisories", "--used")[1])
        self.assertEqual(self.told("advisories", "--used", "--open")["warned"], ["no-source"])
        # An open advisory is never only a number
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1")]
        self.run_command("config", "warn_only=no-source", "warn_only=affected")
        code, output = self.used()
        self.assertEqual(code, depbook.OK)
        self.assertIn("GHSA-1", output)
        self.assertNotIn("alpine", output)

    def test_private_packages_are_counted(self):
        self.run_command("config", "private=npm:b")
        packages = {"node_modules/a": {"version": "1.4.1"}, "node_modules/b": {"version": "1.0.0"}}
        self.file("package-lock.json", {"packages": packages})
        self.assertIn("1 private, so nobody was asked", self.used()[1])

    def test_an_acceptance_that_nothing_needs(self):
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1")]
        for name in ("GHSA-1", "GHSA-9", "publisher"):  # the last is a warning of check
            self.run_command("accept", "npm:a", name, "never called")
        told = self.told("advisories", "--used")
        self.assertEqual(told["unneeded"], [{"package": "npm:a", "name": "GHSA-9"}])
        code, output = self.used()
        self.assertEqual(code, depbook.OK)
        self.assertIn("accept npm:a GHSA-9 --drop", output)
        # Not the whole project, or not everything known: then it may be needed
        self.assertEqual(self.told("advisories", "--used", "npm:a")["unneeded"], [])
        self.assertEqual(self.told("advisories", "--used", "--since", "2026-01-01")["unneeded"], [])
        self.sources["o/a"] = urllib.error.URLError("down")
        depbook.feed.cache_clear()
        with mock.patch.dict(os.environ, {"DEPBOOK_CACHE": str(self.root / "empty")}):
            self.assertEqual(self.told("advisories", "--used")["unneeded"], [])

    def test_an_acceptance_stays_when_gradle_did_not_run(self):
        self.file("gradle.lockfile", {})
        depbook.write(self.project.parent / "gradle.lockfile", "g:a:1.4.1=runtimeClasspath\n")
        depbook.write(self.project.parent / "build.gradle", 'dependencies { implementation "g:a:1.4.1" }\n')
        self.decide(name="maven/g/a")
        self.run_command("accept", "maven:g:a", "GHSA-9", "never called")
        self.assertEqual(self.told("advisories", "--used", "--no-gradle")["unneeded"], [])

    def test_an_acceptance_that_ends_soon(self):
        for name, days in (("GHSA-0", 0), ("GHSA-1", 1), ("GHSA-7", 7), ("GHSA-8", 8)):
            self.run_command("accept", "npm:a", name, "never called", "--until", ago(-days).isoformat())
        self.run_command("accept", "npm:a", "GHSA-5", "never called")
        told = self.told("stale")
        self.assertEqual([(each["name"], each["days"]) for each in told["ending"]], [("GHSA-1", 1), ("GHSA-7", 7)])
        self.run_command("accept", "npm:a", "GHSA-0", "--drop")
        self.run_command("set", "npm:a", "checked=today")
        code, output = self.run_command("stale")
        self.assertEqual(code, depbook.OK, output)
        self.assertIn(f"WARNING npm:a: GHSA-1 counts again in 1 day, from {ago(-1)} on: never called", output)
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            self.assertIn("::warning::npm:a: GHSA-7 counts again in 7 days", self.run_command("stale")[1])
        self.run_command("config", "accept_warn_days=0")
        self.assertEqual(self.told("stale")["ending"], [])

    def test_a_proposal_leaves_these_alone(self):
        self.decide(DECISION.replace("approved", "proposed"))
        self.assertEqual(self.told("stale")["ending"], [])
