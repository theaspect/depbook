# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""The commands that change entries, settings and the installed copy."""

import base64
import contextlib
import io
import os
import re
from pathlib import Path
from unittest import mock

import depbook
from tests.support import TODAY, ProjectTest, ago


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
        self.assertEqual(
            [line.split(":")[0] for line in output.splitlines()], ["npm/never", "npm/old", "npm/remind", "npm/waiting"]
        )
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
        self.run_command(
            "set", "npm:a", "license=MIT", "checked=today", "feeds=https://github.com/o/x", "feeds=https://y"
        )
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

    def test_help(self):
        code, overview = self.run_command()
        self.assertEqual(code, depbook.UNSURE)
        for text in ("decide:", "  audit       is everything", "exit codes:"):
            self.assertIn(text, overview)
        for arguments, expected in {
            ("help",): overview,
            ("--help",): overview,
            ("help", "audit"): "usage: depbook audit ",
            ("help", "repos", "add"): "usage: depbook repos add ",
        }.items():
            output = io.StringIO()
            with contextlib.redirect_stdout(output), self.assertRaises(SystemExit) as stopped:
                depbook.main(arguments)
            self.assertEqual(stopped.exception.code, 0)
            self.assertIn(expected, output.getvalue())

    def test_the_skill_describes_every_command(self):
        skill = depbook.read(Path(depbook.__file__).with_name("SKILL.md"))
        commands = next(action for action in depbook.build_parser()._actions if isinstance(action.choices, dict))
        for name, command in commands.choices.items():
            self.assertIn(f"`{name}", skill)
            for action in command._actions:
                for option in action.option_strings:
                    if option not in ("-h", "--help"):
                        self.assertIn(option, skill, f"{name} {option}")
        for variable in re.findall(r'"(DEPBOOK_[A-Z_]+)"', depbook.read(Path(depbook.__file__))):
            self.assertTrue(variable == "DEPBOOK_HOME" or f"`{variable}`" in skill, variable)  # HOME is for the tests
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
        self.sources = {"/commits/main": {"sha": "abc"}, "?ref=abc": {"content": base64.b64encode(b"v2\r\n").decode()}}
        code, output = self.run_command("update")
        self.assertEqual((code, script()), (depbook.OK, "v2\n"))
        self.assertIn("https://github.com/theaspect/depbook/tree/abc", output)
        self.assertIn("Already up to date", self.run_command("update")[1])

    def test_update_that_fails_halfway_writes_nothing(self):
        script = self.installed()
        self.sources = {
            "/commits/main": {"sha": "abc"},
            "LICENSE": OSError("offline"),
            "?ref=abc": {"content": base64.b64encode(b"v2").decode()},
        }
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
        self.assertEqual(
            self.run_command("list")[1].splitlines(),
            [
                "npm/a: approved ~1.4.0 (build, 2026-12-26), no facts",
                "npm/b: no decision",
            ],
        )
        self.assertEqual(len(self.run_command("list", "APPROVED")[1].splitlines()), 1)
