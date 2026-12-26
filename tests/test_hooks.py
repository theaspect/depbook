# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""The hooks that keep private words out of this public repository, run by a real git on made-up words."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
WORDS = "words = ['\\bsecretproj\\b', '@corp\\.example']\n"


class Hooks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        self.words, self.repository = root / "words.toml", root / "repository"
        self.words.write_text(WORDS, encoding="utf-8")
        shutil.copytree(SCRIPTS, root / "scripts")
        for hook in ("pre-commit", "commit-msg", "pre-push"):
            (root / "scripts/hooks" / hook).chmod(0o755)
        outside = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        self.environment = outside | {
            "PRIVATE_WORDS": str(self.words),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        subprocess.run(["git", "init", "--quiet", "--bare", str(root / "remote")], env=self.environment, check=True)
        subprocess.run(["git", "init", "--quiet", str(self.repository)], env=self.environment, check=True)
        self.git("config", "core.hooksPath", (root / "scripts/hooks").as_posix())
        self.git("config", "user.name", "someone")
        self.git("config", "user.email", "1+someone@users.noreply.github.com")
        self.git("remote", "add", "origin", (root / "remote").as_posix())

    def git(self, *arguments):
        done = subprocess.run(["git", *arguments], cwd=self.repository, env=self.environment, capture_output=True)
        return done.returncode, (done.stdout + done.stderr).decode("utf-8", errors="replace")

    def commit(self, text="fine\n", message="Fine", name="a.txt", *options):
        (self.repository / name).write_text(text, encoding="utf-8")
        self.git("add", "-A")
        return self.git("commit", "-m", message, *options)

    def test_harmless_work_goes_through(self):
        code, output = self.commit()
        self.assertEqual(code, 0, output)
        code, output = self.git("push", "origin", "HEAD:refs/heads/main")
        self.assertEqual(code, 0, output)

    def test_a_private_word_stops_the_commit_wherever_it_is(self):
        for case in ({"text": "ok\n++ from SecretProj\n"}, {"message": "As in secretproj"}, {"name": "secretproj.txt"}):
            code, output = self.commit(**case)
            self.assertNotEqual(code, 0, case)
            self.assertIn("looks private", output)
            self.git("rm", "-r", "--cached", "--quiet", ".")
            for file in self.repository.glob("*.txt"):
                file.unlink()

    def test_taking_a_private_word_out_is_fine(self):
        self.commit("secretproj\n", "Fine", "a.txt", "--no-verify")
        code, output = self.commit("fine\n")
        self.assertEqual(code, 0, output)

    def test_only_the_noreply_address_is_published(self):
        self.git("config", "user.email", "someone@mail.example")
        code, output = self.commit()
        self.assertNotEqual(code, 0)
        self.assertIn("would publish someone@mail.example", output)

    def test_a_push_checks_what_skipped_the_other_hooks(self):
        self.commit("secretproj\n", "Fine", "a.txt", "--no-verify")
        self.commit("fine\n")  # gone from the files, still in the history
        code, output = self.git("push", "origin", "HEAD:refs/heads/main")
        self.assertNotEqual(code, 0)
        self.assertIn("looks private", output)

    def test_a_judged_hit_goes_through_only_where_it_was_judged(self):
        allowed = '[[allowed]]\nmatch = "secretproj"\npath = "a.txt"\n'
        self.words.write_text(WORDS + allowed, encoding="utf-8")
        self.assertIn("has no reason", self.commit("secretproj\n")[1])
        self.words.write_text(WORDS + allowed + 'reason = "another one"\n', encoding="utf-8")
        code, output = self.commit("secretproj\n")
        self.assertEqual(code, 0, output)
        self.assertNotEqual(self.commit("secretproj\n", name="b.txt")[0], 0)

    def test_a_verdict_holds_in_its_repository_only(self):
        for name, passes in {"remote": True, "another": False}.items():
            verdict = f'[[allowed]]\nmatch = "secretproj"\nrepository = "{name}"\nreason = "its own name"\n'
            self.words.write_text(WORDS + verdict, encoding="utf-8")
            self.assertEqual(self.commit(f"secretproj {name}\n")[0] == 0, passes, name)

    def test_the_whole_history_can_be_searched(self):
        self.commit("other\n")
        self.words.write_text("words = ['other']\n", encoding="utf-8")  # a word that came later
        done = subprocess.run(
            [sys.executable, "-I", str(SCRIPTS / "privacy_scan.py"), "history"],
            cwd=self.repository,
            env=self.environment,
            capture_output=True,
        )
        self.assertEqual(done.returncode, 1)
        self.assertIn(b"a.txt: 'other'", done.stderr)

    def test_without_the_list_nothing_passes(self):
        self.words.unlink()
        code, output = self.commit()
        self.assertNotEqual(code, 0)
        self.assertIn("no list of private words", output)
