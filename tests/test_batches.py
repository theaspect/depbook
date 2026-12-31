# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""Many decisions at once, the newest version that may be taken, what git knows of a file, and what was accepted."""

import datetime
import subprocess
from unittest import mock

import depbook
from tests.support import BOOK, DECISION, TODAY, ago, feed_advisory, osv_advisory
from tests.test_proposals import Scripted

DEPS = """
[[package]]
package = "npm:a@1.4.1"
versions = ["~1.4.0"]
why = "tables"
covers = ["npm:@a/*"]
facts = {license = "MIT", repository = "https://github.com/o/a"}
pinned = [{file = "web/a.js"}, {file = "web/a.js.txt", text = "a 1.4.1", version = "1.4.1"}]
only = {"~1.4.0" = ["web"]}
accepted = [{ids = ["GHSA-1", "GHSA-2"], reason = "never called", in = ["web"], until = 2999-02-01}]
added = {by = "Ann", why = "tables"}

[[package]]
package = "generic:b@2.0"
why = "a tool"
scope = "tool"
"""


class Batches(Scripted):
    def setUp(self):
        super().setUp()
        self.top = self.project.parent
        depbook.write(self.top / "web/a.js", "x")
        depbook.write(self.top / "web/a.js.txt", "a 1.4.1")
        depbook.write(self.top / "deps.toml", DEPS)

    def files(self):
        return sorted(path.name for path in self.project.rglob("*.md"))

    def test_all_are_proposed(self):
        self.assertEqual(self.run_command("apply", "deps.toml", "--dry-run")[0], depbook.OK)
        self.assertEqual(self.files(), [])
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-3")]
        self.sources["registry.npmjs.org"] = {
            "time": {"created": "2020-01-01T00:00:00Z", "1.4.1": "2026-01-01T00:00:00Z"},
            "versions": {"1.4.1": {"license": "MIT"}},
            "dist-tags": {"latest": "1.4.1"},
            "maintainers": [1, 2],
        }
        code, output = self.run_command("apply", "deps.toml")
        self.assertEqual(code, depbook.NO)  # an advisory is open
        self.assertIn("| npm:a@1.4.1 | 2026-01-01 | 1.4.1 | MIT | 2 |", output)
        self.assertIn("| yes | GHSA-3 |", output)
        decision = depbook.header(self.project / "decisions/npm/a.md")
        self.assertEqual((decision["status"], decision["versions"]), ("proposed", ["~1.4.0"]))
        self.assertEqual(decision["only"], {"~1.4.0": ["web"]})
        self.assertEqual(decision["pinned"]["web/a.js.txt"], {"text": "a 1.4.1", "version": "1.4.1"})
        self.assertEqual(decision["accepted"]["GHSA-2"]["until"], datetime.date(2999, 2, 1))
        self.assertEqual(decision["added"], {"date": TODAY, "by": "Ann", "why": "tables"})
        self.assertIn("## Looked up", depbook.read(self.ours()))
        self.assertEqual(depbook.header(self.ours())["license"], "MIT")
        self.assertEqual(self.run_command("lint")[1], "Everything is in order\n")

        code, output = self.run_command("apply", "deps.toml")  # they are there now
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("has a decision already", output)

    def test_one_mistake_stops_all(self):
        for old, new, expected in (
            ('why = "a tool"', "", "needs package and why"),
            ('scope = "tool"', 'scope = "toy"', "scope toy"),
            ('scope = "tool"', "scop = 1", "scop: unknown"),
            ('"~1.4.0"]\nwhy', '"*"]\nwhy', "can't read the range *"),
            ("web/a.js.txt", "web/none", "Not a file or folder"),
            ('text = "a 1.4.1"', 'text = "a 9"', "no longer has a 9"),
            ('text = "a 1.4.1"', "txt = 1", "pinned: takes"),
            ('version = "1.4.1"', "version = 1", "are texts"),
            ("npm:@a/*", "npm:a*", "needs an owner"),
            ('by = "Ann", ', "", "added: needs by"),
            ('["GHSA-1", "GHSA-2"]', "[]", "needs ids"),
            ('reason = "never called"', "why = 1", "accepted: takes"),
            ('in = ["web"]', 'in = "web"', "Not a list"),
            ('license = "MIT"', "license = 1", "facts: license"),
            ("generic:b@2.0", "npm:a@1.4.1", "is there twice"),
            ("generic:b@2.0", "generic:b", "Which version"),
            ('[[package]]\npackage = "generic', '[other]\npackage = "generic', "and nothing else"),
        ):
            self.assertIn(old, DEPS)
            depbook.write(self.top / "deps.toml", DEPS.replace(old, new))
            code, output = self.run_command("apply", "deps.toml")
            self.assertEqual(code, depbook.UNSURE, new)
            self.assertIn(expected, output)
            self.assertEqual(self.files(), [])
        self.assertEqual(self.run_command("apply", "none.toml")[0], depbook.UNSURE)

    def test_a_full_disk_leaves_everything_as_it_was(self):
        self.decide(DECISION, "npm/z")
        before = self.project / "decisions/npm/z.md"
        real = depbook.write
        calls = []

        def write(path, text):
            calls.append(path)
            if len(calls) == 3:
                raise OSError("disk full")
            real(path, text)

        files = {before: "new", self.project / "x.md": "x", self.project / "y.md": "y"}
        with mock.patch.object(depbook, "write", write), self.assertRaises(OSError):
            depbook.write_all(files)
        self.assertEqual(depbook.read(before), DECISION)
        self.assertEqual(self.files(), ["z.md"])

    def test_a_private_one_is_not_asked_about(self):
        self.run_command("config", "private=npm:a")
        depbook.write(self.top / "deps.toml", '[[package]]\npackage = "npm:a@1.4.1"\nwhy = "x"\n')
        self.assertEqual(self.run_command("apply", "deps.toml")[0], depbook.UNSURE)
        self.assertEqual(self.asked, [])

    # --- the newest that may be taken

    def publish(self, latest=None, **days):
        """a's versions, by how many days ago: v1_5_0=3"""
        times = {name[1:].replace("_", "."): f"{ago(age)}T00:00:00Z" for name, age in days.items()}
        self.sources["registry.npmjs.org"] = {
            "time": times,
            "versions": {each: {} for each in times},
            "dist-tags": {"latest": latest or [*times][-1]},
        }
        depbook.write(self.ours(), BOOK)

    def test_the_newest(self):
        self.publish(v1_4_1=300, v1_5_0=100, v1_6_0=3)
        code, output = self.run_command("newest", "npm:a")
        self.assertEqual(code, depbook.OK)
        self.assertIn(f"1.6.0 is newer, and old enough on {TODAY + datetime.timedelta(11)}", output)
        self.assertIn("npm:a@1.5.0: released", output)
        self.assertIn("npm:a@1.4.1: released", self.run_command("newest", "npm:a", "--versions", "~1.4.0")[1])
        self.assertEqual(self.run_command("newest", "npm:a", "--versions", "~1.6.0")[0], depbook.NO)
        self.publish("1.4.1", v1_4_1=300, v1_5_0=100)  # above latest: for a few to try
        self.assertEqual(self.read("newest", "npm:a")["version"], "1.4.1")
        self.assertEqual(self.run_command("newest", "npm:a@1.4.1")[0], depbook.UNSURE)

    def test_the_newest_without_an_advisory(self):
        self.publish(v1_4_1=300, v1_7_0=100)
        self.sources["o/a"] = [feed_advisory("GHSA-9", ">= 1.6.5, < 1.8", fixed="1.8")]
        told = self.read("newest", "npm:a")
        self.assertEqual(told["left_out"], [{"version": "1.7.0", "advisories": ["GHSA-9"]}])
        self.assertEqual(told["version"], "1.4.1")
        self.sources["o/a"] = TimeoutError("slow")
        depbook.feed.cache_clear()
        with mock.patch.object(depbook, "kept_feed", return_value=None):
            self.assertEqual(self.run_command("newest", "npm:a")[0], depbook.UNSURE)
        self.sources["registry.npmjs.org"] = TimeoutError("slow")
        self.assertEqual(self.run_command("newest", "npm:a")[0], depbook.UNSURE)
        self.assertEqual(self.run_command("newest", "generic:a")[0], depbook.UNSURE)

    def test_which_versions_are_meant_for_everybody(self):
        for version, is_full in {
            "1.5": True, "33.4.0-jre": True, "4.1.1.Final": True, "1.5-rc1": False, "1.5-M2": False, "1.5b1": False,
            "2.0-alpha-1": False, "main": False, "1.5-SNAPSHOT": False,
        }.items():  # fmt: skip
            self.assertEqual(depbook.is_full(version), is_full, version)

    def test_a_variant_stays_what_it_is(self):
        versions = "".join(f"<version>{each}</version>" for each in ("31.0-jre", "33.4-android", "33.4-jre"))
        self.sources = {
            "maven-metadata.xml": f"<metadata><versioning><versions>{versions}</versions></versioning></metadata>",
            "https://api.osv.dev": [],
        }
        depbook.write(self.ours("maven/g/a"), BOOK)
        self.sources["o/a"] = []
        with mock.patch.object(depbook, "maven_date", return_value=depbook.moment("2026-01-01T00:00:00Z")):
            self.assertEqual(self.read("newest", "maven:g:a")["version"], "33.4-jre")
            self.assertEqual(self.read("newest", "maven:g:a", "--versions", "<32")["version"], "31.0-jre")
            self.decide(DECISION.replace("~1.4.0", "33.0-android"), "maven/g/a")
            self.assertEqual(self.read("newest", "maven:g:a")["version"], "33.4-android")

    def test_versions_of_the_other_registries(self):
        date = "2026-01-01T00:00:00Z"
        self.sources = {
            "pypi.org/simple": {
                "files": [
                    {"filename": "a-1.0.tar.gz", "upload-time": date},
                    {"filename": "a-1.1-py3-none-any.whl", "upload-time": date, "yanked": "broken"},
                ]
            },
            "/releases?": [
                {"tag_name": "v1.0", "published_at": date},
                {"tag_name": "v2.0", "published_at": date, "prerelease": True},
                {"tag_name": "v3.0", "draft": True},
            ],
        }
        self.assertEqual([*depbook.releases_of("pypi/a", depbook.CONFIG)], ["1.0"])
        self.assertEqual([*depbook.releases_of("pypi/a", depbook.CONFIG, every=True)], ["1.0", "1.1"])
        self.assertEqual([*depbook.releases_of("github/o/a", depbook.CONFIG)], ["v1.0"])
        with self.assertRaises(OSError):
            depbook.releases_of("maven/g/a", depbook.CONFIG)

    def test_a_fix_that_is_too_new(self):
        self.publish(v1_4_1=300, v1_5_0=4)
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1", fixed="1.5.0")]
        day = TODAY + datetime.timedelta(10)
        code, output = self.run_command("advisories", "npm:a@1.4.1")
        self.assertEqual(code, depbook.NO)
        self.assertIn(f"its fix 1.5.0 is of {ago(4)}, and old enough on {day}", output)
        self.assertIn(f'accept npm:a GHSA-1 "why" --until {day}', output)
        depbook.released_on.cache_clear()
        self.publish(v1_4_1=300, v1_5_0=40)
        self.assertNotIn("its fix", self.run_command("advisories", "npm:a@1.4.1")[1])

    # --- what was accepted

    def test_the_accepted_ones(self):
        self.decide()
        self.run_command("accept", "npm:a", "GHSA-1", "never called", "--until", "2999-02-01", "--in", "web")
        self.run_command("accept", "npm:a", "GHSA-2", "old", "--until", "2020-01-01")
        [first, second] = self.read("list", "--accepted")["accepted"]
        self.assertEqual((first["until"], first["last_day"], first["in"]), ("2999-02-01", "2999-01-31", ["web"]))
        self.assertEqual((first["expired"], second["expired"]), (False, True))
        self.assertIn("until 2999-01-31 and including it", self.run_command("list", "--accepted", "ghsa-1")[1])
        self.assertIn("Accepted advisories and warnings: 2, expired: 1", self.run_command("show", "npm:a")[1])

    # --- smaller things

    def test_a_proposal_for_some_folders(self):
        self.decide()
        self.run_command("propose", "npm:a@1.5.0", "--why", "new", "--in", "web")
        self.assertEqual(self.run_command("lint")[1].count("pending"), 0)
        self.assertIn("propose --in", self.run_command("limit", "npm:a", "1.5.0", "web")[1])
        self.run_command("approve", "npm:a")
        decision = depbook.header(self.project / "decisions/npm/a.md")
        self.assertEqual((decision["status"], decision["only"]), ("approved", {"1.5.0": ["web"]}))
        self.assertEqual(self.run_command("audit")[0], depbook.OK)

    def test_covers_with_a_comma(self):
        self.decide()
        self.run_command("set", "npm:a", "covers=npm:@a/*, npm:@b/*", "versions=[1.0, 2.0)")
        decision = depbook.header(self.project / "decisions/npm/a.md")
        self.assertEqual((decision["covers"], decision["versions"]), (["npm:@a/*", "npm:@b/*"], ["[1.0, 2.0)"]))

    # --- git

    def git(self, *arguments, by="Ann", day="2020-01-01"):
        who = ("-c", f"user.name={by}", "-c", "user.email=x@example.com", "-c", "commit.gpgsign=false")
        environment = {"GIT_AUTHOR_DATE": f"{day}T10:00:00", "GIT_COMMITTER_DATE": f"{day}T10:00:00"}
        with mock.patch.dict(depbook.os.environ, environment):
            command = ["git", "-C", str(self.top), "-c", "core.autocrlf=false", "-c", "core.hooksPath=none", *who]
            subprocess.run([*command, *arguments], check=True, capture_output=True)

    def test_who_added_a_file(self):
        self.decide()
        self.git("init")
        depbook.write(self.top / "lib/a.js", "".join(f"{number}\n" for number in range(200)))
        self.git("add", "lib")
        self.git("commit", "-m", "Add ::error::it")
        self.git("mv", "lib/a.js", "web/b.js")
        self.git("commit", "-m", "Move", by="Bob", day="2021-01-01")
        code, output = self.run_command("origin", "npm:a", "added", "--from-git", "web/b.js")
        self.assertEqual(code, depbook.OK)
        self.assertIn("Bob: moved lib/a.js to web/b.js", output)
        self.assertIn("origin npm:a added --by Ann --date 2020-01-01 --link ", output)
        self.assertNotIn("added", depbook.header(self.project / "decisions/npm/a.md"))
        depbook.write(self.top / "web/b.js", depbook.read(self.top / "web/b.js") + "more\n")
        self.git("commit", "-a", "-m", "Update", by="Cid O'X", day="2022-01-01")
        told = self.read("origin", "npm:a", "updated", "--from-git", "web/b.js")
        self.assertEqual((told["proposed"]["by"], told["proposed"]["date"]), ("Cid O'X", "2022-01-01"))
        self.assertEqual(self.run_command("origin", "npm:a", "added", "--from-git", "web/a.js")[0], depbook.UNSURE)
        self.assertEqual(self.run_command("origin", "npm:a", "added", "--by", "Ann")[0], depbook.UNSURE)

    def test_without_git(self):
        self.decide()
        with mock.patch.object(depbook.subprocess, "run", side_effect=OSError("no git")):
            code, output = self.run_command("origin", "npm:a", "added", "--from-git", "web/a.js")
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("Can't ask git", output)
