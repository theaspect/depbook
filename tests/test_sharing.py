# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""Facts between projects: sync, take, repos and share."""

import os
from unittest import mock

import depbook
from tests.support import DECISION, ProjectTest, ago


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

    def test_suggest_finds_facts_on_what_has_no_decision(self):
        files = self.project.parent
        depbook.write(files / "package.json", '{"dependencies": {"a": "1.4.1", "b": "2.0.0", "c": "^3", "d": "1.0.0"}}')
        self.decide(name="npm/d")
        (self.project / "decisions/npm/a.md").unlink()
        depbook.write(self.other, facts("theirs", ago(2)).replace("+++\ntheirs", 'reviewed = "1.4.0"\n+++\ntheirs'))
        depbook.write(self.other.with_name("c.md"), facts("c", ago(2)))
        depbook.write(self.other.parents[2] / "decisions/npm/a.md", DECISION)
        code, output = self.run_command("suggest")
        self.assertEqual(code, depbook.OK)
        self.assertIn("npm/a: facts from other, no license, reviewed 1.4.0", output)
        self.assertIn("here it is 1.4.1: look at what changed", output)
        self.assertIn("Nobody has facts on: npm/b", output)
        self.assertNotIn("npm/d", output)
        self.assertFalse(self.ours().exists())
        output = self.run_command("suggest", "--copy")[1]
        self.assertIn("not copied: the files don't say its version", output)  # c
        decision, text = depbook.split_entry(self.project / "decisions/npm/a.md")
        self.assertEqual((decision["status"], decision["versions"]), ("proposed", ["1.4.1"]))
        self.assertNotIn("Secret", text)
        self.assertIn("theirs", self.ours().read_text())
        self.assertEqual(self.run_command("sync")[0], depbook.OK)
        self.assertIn("a decision here already", self.run_command("suggest", "npm:a", "--copy")[1])

    def test_suggest_names_the_neighbours_it_may_ask(self):
        depbook.write(self.root / "near/.depbook/config.toml", 'group = "work"\n')
        depbook.write(self.root / "apart/.depbook/config.toml", 'group = "personal"\n')
        output = self.run_command("suggest")[1]
        self.assertIn(f"repos add {self.root / 'near'}", output)
        self.assertNotIn("apart", output)
        self.assertNotIn(f"repos add {self.root / 'other'}", output)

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
