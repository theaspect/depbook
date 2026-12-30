# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""Decisions on many packages, for some places, on files no package manager installs, and who made them."""

import time
from unittest import mock

import depbook
from tests.support import DECISION, feed_advisory, osv_advisory
from tests.test_usage import Usage as UsageTest

DIGEST = f"sha256:{'d' * 64}"


FIRST = '[first]\nby = "Ann"\nlink = "x"\nversions = ["~1.4"]\n'


class Decisions(UsageTest):
    """Shares the helpers of the usage tests, not their tests."""

    def lock(self, folder="", **versions):
        self.file(
            f"{folder}package-lock.json",
            {"packages": {f"node_modules/{k}": {"version": v} for k, v in versions.items()}},
        )

    def says(self, code, text, *arguments):
        actual, output = self.run_command(*arguments)
        self.assertIn(text, output)
        self.assertEqual(actual, code, output)

    # Families

    def test_one_decision_covers_a_family(self):
        self.decide(DECISION.replace("scope", 'covers = ["maven:io.x:*"]\nscope'), "maven/io.x/bom")
        self.sources["repo1.maven.org"] = "<project/>"
        self.assertIn("Approved: ~1.4.0", self.run_command("check", "maven:io.x:core@1.4.1")[1])
        self.assertIn("by maven/io.x/bom", self.run_command("check", "maven:io.x:core@1.4.1")[1])
        self.assertIn("no decision", self.run_command("check", "maven:io.xy:core@1.4.1")[1])
        self.says(depbook.OK, "covered by maven/io.x/bom", "show", "maven:io.x:core")
        self.says(depbook.UNSURE, "maven/io.x/bom covers", "approve", "maven:io.x:core")

    def test_its_own_decision_beats_the_family(self):
        self.decide(DECISION.replace("scope", 'covers = ["npm:@s/*"]\nscope'), "npm/@s/all")
        self.decide(DECISION.replace("approved", "rejected"), "npm/@s/bad")
        self.assertIn("'rejected'", self.run_command("check", "npm:@s/bad@1.4.1")[1])

    def test_a_wildcard_needs_an_owner(self):
        self.decide()
        shared = ("docker:ghcr.io/*", "docker:localhost:5000/*", "maven:io.github.*:*", "maven:com.github.*:*")
        for pattern in (
            "npm:lit-*",
            "npm:*",
            "maven:com.*:*",
            "maven:*:a",
            "pypi:a*",
            "generic:x*",
            "npm:@s/a@1",
            *shared,
        ):
            self.assertEqual(self.run_command("set", "npm:a", f"covers={pattern}")[0], depbook.UNSURE, pattern)
        for pattern in (
            "npm:@s/*",
            "npm:b",
            "maven:io.x:*",
            "maven:com.x.*:*",
            "github:o/*",
            "docker:o/*",
            "docker:ghcr.io/o/*",
            "maven:io.github.o:*",
            "maven:io.github.o.*:*",
        ):
            self.says(depbook.OK, "proposed", "set", "npm:a", f"covers={pattern}")  # a new question for the user
        self.decide(DECISION.replace("scope", 'covers = ["npm:*"]\nscope'))  # written by hand
        self.assertIn("no decision", self.run_command("check", "npm:b@1.4.1")[1])
        self.assertIn("a * needs an owner", self.run_command("lint")[1])

    def test_facts_of_the_family_say_where_to_ask(self):
        self.decide(DECISION.replace("scope", 'covers = ["npm:b"]\nscope'))
        depbook.write(self.ours(), '+++\nrepository = "https://github.com/o/a"\n+++\n')
        self.lock(b="1.4.1")
        self.sources["o/a"] = [feed_advisory("GHSA-1", "< 1.6", name="b")]
        self.says(depbook.NO, "npm/b@1.4.1: 1", "advisories", "--used")

    # What others bring along

    def test_a_decision_on_what_comes_along_counts(self):
        self.file("package.json", {"dependencies": {}})
        self.lock(a="1.4.1")
        self.decide()
        self.assertEqual(self.run_command("audit")[0], depbook.OK)
        self.lock(a="1.5.0")
        self.says(depbook.OK, "outside what is approved here: npm/a@1.5.0", "audit")
        self.run_command("set", "npm:a", "via=npm:a-parent")  # held on purpose
        self.says(depbook.NO, "outside ~1.4.0. Another package brings it in", "audit")

    def test_what_is_held_counts_in_every_copy(self):
        self.file("package.json", {"overrides": {"parent": {"a": "1.4.1"}}})
        packages = {"node_modules/a": {"version": "1.4.1"}, "node_modules/x/node_modules/a": {"version": "1.1.0"}}
        self.file("package-lock.json", {"packages": packages})
        self.decide()
        self.assertEqual(self.run_command("audit")[0], depbook.OK)
        self.run_command("set", "npm:a", "via=npm:parent")
        self.says(depbook.NO, "npm/a@1.1.0: Not approved: 1.1.0 is outside ~1.4.0", "audit")

    def test_overrides_need_a_decision(self):
        self.file(
            "package.json",
            {
                "dependencies": {"direct": "1.0.0"},
                "overrides": {"a": "1.4.1", "p@^2": {".": "2.0.1", "@s/b": "3.0.0"}, "direct": "$direct"},
                "resolutions": {"x/@s/c": "4.0.0", "**/d": "npm:real@5.0.0"},
                "pnpm": {"overrides": {"q@1>e@>=2": "6.0.0", "gone": "-"}},
            },
        )
        self.assertEqual(
            self.declared(),
            {
                ("npm/direct", "1.0.0"),
                ("npm/a", "1.4.1"),
                ("npm/p", "2.0.1"),
                ("npm/@s/b", "3.0.0"),
                ("npm/@s/c", "4.0.0"),
                ("npm/real", "5.0.0"),
                ("npm/e", "6.0.0"),
            },
        )

    def test_the_feed_of_what_comes_along_is_found(self):
        self.lock(b="1.4.1")
        self.sources = {
            "registry.npmjs.org/b/1.4.1": {"repository": {"url": "git+https://github.com/o/b.git"}},
            "o/b/security-advisories": [feed_advisory("GHSA-1", "< 1.6", name="b")],
            **self.sources,
        }
        self.says(depbook.NO, "npm/b@1.4.1: 1", "advisories", "--used")
        self.says(depbook.NO, "GHSA-1", "advisories", "npm:b@1.4.1")
        self.lock(b="1.4.1", c="1.4.1")
        self.sources["registry.npmjs.org/c/1.4.1"] = {"repository": "o/c"}
        self.sources = {"registry.npmjs.org/c/1.4.1": {"repository": "o/c"}, **self.sources}
        with mock.patch.dict(depbook.GITHUB, {"left": 0, "until": time.time() + 60}):
            self.says(depbook.NO, "1 of 2 projects' own feeds weren't read", "advisories", "--used")
        self.lock(b="1.4.1")
        depbook.feed.cache_clear()
        self.sources["o/b/security-advisories"] = OSError("offline")
        self.says(depbook.UNSURE, "no answer from the feeds of o/b", "advisories", "--used")
        self.sources["o/b/security-advisories"] = []
        self.says(depbook.OK, "For 1 of them no source had anything", "advisories", "--used")

    def test_repositories_in_registries(self):
        config = depbook.CONFIG
        self.sources = {
            "/g/a/1/a-1.pom": '<project xmlns="http://maven.apache.org/POM/4.0.0"><url>https://a.org</url><parent>'
            "<groupId>g</groupId><artifactId>p</artifactId><version>2</version></parent></project>",
            "/g/p/2/p-2.pom": "<project><scm><connection>scm:git:git@github.com:o/p.git</connection></scm></project>",
            "/g/bad/1/": "<project>&oops;",
            "pypi.org/pypi/x/1": {
                "info": {
                    "project_urls": {"Funding": "https://github.com/sponsors/x", "Source": "https://github.com/o/x"}
                }
            },
            "npmjs.org/short/1": {"repository": "github:o/short"},
            "npmjs.org/lab/1": {"repository": "https://gitlab.com/o/lab"},
        }
        for key, expected in {
            "maven/g/a": "o/p",
            "maven/g/bad": "",
            "pypi/x": "o/x",
            "npm/short": "o/short",
            "npm/lab": "",
            "generic/x": "",
        }.items():
            self.assertEqual(depbook.repository_of(key, "1", config), expected, key)

    # Places

    def test_a_range_for_some_places_only(self):
        self.decide(DECISION.replace('"~1.4.0"', '"~1.4.0", "~2.0.0"'))
        self.file("old/package.json", {"dependencies": {"a": "~2.0.0"}})
        self.file("new/package.json", {"dependencies": {"a": "~1.4.0"}})
        self.lock("old/", a="2.0.1")
        self.lock("new/", a="1.4.1")
        self.says(depbook.OK, '"~2.0.0" = ["old"]', "limit", "npm:a", "~2.0.0", "old")
        self.assertEqual(self.run_command("audit")[0], depbook.OK)
        self.file("new/package.json", {"dependencies": {"a": "~2.0.0"}})
        self.lock("new/", a="2.0.1")
        self.says(depbook.NO, "Not approved in new/package.json: 2.0.1 is only for old", "audit")
        self.assertIn("say where you use it", self.run_command("check", "npm:a@2.0.1")[1])
        self.assertIn("Approved: ", self.run_command("check", "npm:a@2.0.1", "--in", "old")[1])
        self.assertIn("Not approved in new", self.run_command("check", "npm:a@2.0.1", "--in", "new")[1])
        self.says(depbook.UNSURE, "Its versions are", "limit", "npm:a", "~3", "old")
        self.says(depbook.UNSURE, "Not a file or folder", "limit", "npm:a", "~2.0.0", "nowhere")
        self.assertNotIn("only", self.run_command("approve", "npm:a", "--versions", "~1.4.0")[1])

    def test_gradle_projects_are_places(self):
        self.gradle_project(versions='~1.4.0", "~1.2.0')
        self.file("old/x", "")
        run = self.gradle_says(("library", "g:a", "1.2.1", str(self.project.parent / "old")))
        self.run_command("limit", "maven:g:a", "~1.2.0", "old")
        self.assertEqual(self.run_command("audit")[0], depbook.OK, self.run_command("audit")[1])
        run.return_value.append(("library", "g:a", "1.2.1", str(self.project.parent / "new")))
        self.says(depbook.NO, "Not approved in new: 1.2.1 is only for old", "audit")

    def test_an_advisory_accepted_in_some_places_only(self):
        self.decide()
        self.lock("docs/", a="1.4.1")
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1")]
        self.run_command("accept", "npm:a", "GHSA-1", "only the docs are built with it", "--in", "docs")
        self.says(depbook.OK, "[accepted]", "advisories", "--used")
        self.says(depbook.NO, "[accepted only in docs]", "advisories", "npm:a@1.4.1")
        self.lock("web/", a="1.4.1")
        self.says(depbook.NO, "[accepted only in docs]", "advisories", "--used")

    # What no package manager installs

    def test_docker_images(self):
        self.file(
            "web.Dockerfile",
            f"ARG BASE=node:22-slim@{DIGEST}\nFROM --platform=linux/amd64 $BASE AS build\n# FROM evil\n"
            "FROM ghcr.io/o/run:1\nCOPY --from=build /a /b\nCOPY --from=o/tools:2 /a /b\nFROM $OUTSIDE\nFROM scratch\n",
        )
        self.file(".github/workflows/ci.yml", "steps:\n  - uses: docker://alpine:3\n")
        self.assertEqual(
            self.declared(),
            {("docker/node", DIGEST), ("docker/ghcr.io/o/run", "1"), ("docker/o/tools", "2"), ("docker/alpine", "3")},
        )
        self.assertEqual(
            self.usage().notes, ["web.Dockerfile: $OUTSIDE comes from outside the file. Pin it where it is set"]
        )
        self.file(".github/workflows/ci.yml", "")
        self.file("web.Dockerfile", "FROM node:22\n")
        self.decide(DECISION.replace("~1.4.0", f'22", "{DIGEST}'), "docker/node")
        self.says(depbook.NO, "docker/node@22: Not pinned", "audit")
        self.file("web.Dockerfile", f"FROM node:22@{DIGEST}\n")
        self.assertEqual(self.run_command("audit")[0], depbook.OK)

    def test_copied_files_and_loaded_scripts_must_be_pinned(self):
        self.file("web/chart.min.js", "code 1.4.1\r\n")
        self.file(
            "web/main.html",
            '<!-- <script src="https://old/x.js"> --><script src="/own.js"></script><link rel="icon" href="https://x/i">'
            '<script\n src="https://cdn/a@1.4.1.js" integrity="sha384-x"></script>',
        )
        code, output = self.run_command("audit")
        self.assertEqual(code, depbook.NO)
        self.assertIn("web/chart.min.js is somebody else's file", output)
        self.assertIn("web/main.html loads https://cdn/a@1.4.1.js", output)
        self.assertEqual(output.count("NO "), 2, output)
        self.decide()
        self.run_command("pin", "npm:a", "web/chart.min.js")
        self.run_command("pin", "npm:a", "web/main.html", "sha384-x")
        self.assertEqual(self.run_command("audit")[0], depbook.OK, self.run_command("audit")[1])
        self.assertEqual(self.run_command("lint")[1].count("pinned"), 0)
        (self.project.parent / "web/chart.min.js").write_bytes(b"code 1.4.1\n")  # the same on another system
        self.assertEqual(self.run_command("audit")[0], depbook.OK)
        self.file("web/chart.min.js", "code 1.4.1 and more\n")
        self.says(depbook.NO, "web/chart.min.js has changed since it was approved", "audit")
        (self.project.parent / "web/chart.min.js").unlink()
        self.says(depbook.NO, "is gone", "audit")
        self.run_command("pin", "npm:a", "web/chart.min.js", "--drop")
        self.assertEqual(self.run_command("audit")[0], depbook.OK)
        self.says(depbook.UNSURE, "no longer has 9.9", "pin", "npm:a", "web/main.html", "9.9")
        self.decide(DECISION.replace("approved", "proposed") + "")
        self.assertEqual(self.run_command("audit")[0], depbook.NO)

    def test_a_page_is_read_as_a_browser_does(self):
        for tag in (
            "<script src=https://cdn/x.js></script>",
            '<script data-x="a>b" src="https://cdn/x.js"></script>',
            '<script data-src="/own.js" src="//cdn/x.js"></script>',
            "<LINK HREF='https://cdn/x.css' REL=StyleSheet>",
        ):
            self.file("main.html", f"<p>{tag}")
            self.says(depbook.NO, "main.html loads", "audit")
        self.file("main.html", '<link rel="icon" href="https://cdn/i"><script src="/own.js"></script>')
        self.assertEqual(self.run_command("audit")[0], depbook.OK)

    def test_another_content_is_another_question(self):
        self.decide()
        self.file("x.min.js", "one")
        self.assertNotIn("proposed", self.run_command("pin", "npm:a", "x.min.js")[1])
        self.assertNotIn("proposed", self.run_command("pin", "npm:a", "x.min.js")[1])
        self.file("x.min.js", "two")
        self.assertIn("proposed", self.run_command("pin", "npm:a", "x.min.js")[1])
        self.run_command("approve", "npm:a")
        self.run_command("limit", "npm:a", "~1.4.0", "x.min.js")
        self.assertIn("proposed", self.run_command("limit", "npm:a", "~1.4.0", "--drop")[1])

    # Who, when and why

    def test_who_approved(self):
        self.decide()
        self.says(depbook.OK, 'by = "Ann"', "approve", "npm:a", "--by", "Ann", "--link", "https://x/1")
        self.assertNotIn("Ann", self.run_command("approve", "npm:a")[1])  # another yes
        self.run_command("config", "approvers=npm:Ann", "approvers_decide=all")
        self.says(depbook.UNSURE, "only Ann approves npm: packages", "approve", "npm:a", "--by", "Bob", "--link", "x")
        self.says(depbook.NO, "only Ann approves npm: packages", "lint")
        self.run_command("approve", "npm:a", "--by", "Ann", "--link", "https://x/1")
        self.assertNotIn("Ann", self.run_command("lint")[1])
        self.assertNotIn('\nby = "Ann"', self.run_command("set", "npm:a", "versions=~2.0")[1])

    def test_an_update_of_what_the_approver_approved(self):
        self.decide()
        self.run_command("config", "approvers=npm:Ann", "approvers_decide=new")
        by_bob = ("approve", "npm:a", "--by", "Bob")
        self.says(depbook.UNSURE, "only Ann approves new npm: packages", *by_bob)
        self.run_command("approve", "npm:a", "--by", "Ann", "--link", "https://x/1")
        self.run_command("set", "npm:a", "versions=~2.0")
        code, output = self.run_command("approve", "npm:a")
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("say with --by who approves the update of what Ann approved", output)
        self.assertNotIn("--link", output)
        self.says(depbook.OK, 'by = "Bob"', *by_bob)
        self.assertNotIn("Ann", self.run_command("lint")[1])
        self.run_command("set", "npm:a", "versions=~3.0")
        self.says(depbook.OK, '"link" = "https://x/1"', *by_bob)  # Ann's yes outlives any number of updates
        self.run_command("config", "approvers_decide=all")
        self.says(depbook.NO, "only Ann approves npm: packages", "lint")

    def test_a_first_yes_that_cannot_be_read(self):
        self.run_command("config", "approvers=npm:Ann", "approvers_decide=new")
        for first in (
            'first = "Ann"',
            'first = ["Ann"]',
            "[first]\nby = 1",
            FIRST.replace('["~1.4"]', "[1]"),
            FIRST + "folders = [3]",
            '[first]\nby = "Ann"',
        ):
            self.decide(DECISION.replace("+++\nSecret", f"{first}\n+++\nSecret"))
            self.says(depbook.NO, "first", "lint")
            self.says(depbook.UNSURE, "only Ann approves new npm: packages", "approve", "npm:a", "--by", "Bob")

    def test_what_the_approver_decides_again(self):
        self.decide()
        self.run_command("config", "approvers=npm:Ann", "approvers_decide=new")
        by_ann = ("approve", "npm:a", "--by", "Ann", "--link", "https://x/1")
        by_bob = ("approve", "npm:a", "--by", "Bob", "--link", "https://x/2")
        self.run_command(*by_ann)
        self.run_command("set", "npm:a", "covers=npm:@a/*")
        self.says(depbook.UNSURE, "only Ann approves new npm: packages", *by_bob)
        self.run_command(*by_ann)
        self.assertEqual(self.run_command(*by_bob)[0], depbook.OK)
        self.run_command("reject", "npm:a", "hijacked")
        self.says(depbook.UNSURE, "only Ann approves new npm: packages", *by_bob)
        self.run_command(*by_ann)
        self.run_command("config", "approvers=npm:Cid")
        self.says(depbook.UNSURE, "only Cid approves new npm: packages", *by_bob)

    def test_what_each_level_asks(self):
        by_ann = ("approve", "npm:a", "--by", "Ann", "--link", "https://x/1")
        for level, first, minor, major in [
            ("none", depbook.OK, depbook.OK, depbook.OK),
            ("new", depbook.UNSURE, depbook.OK, depbook.OK),
            ("major", depbook.UNSURE, depbook.OK, depbook.UNSURE),
            ("all", depbook.UNSURE, depbook.UNSURE, depbook.UNSURE),
        ]:
            with self.subTest(level):
                self.decide()
                self.run_command("config", "approvers=npm:Ann", f"approvers_decide={level}")
                by_bob = ("approve", "npm:a", "--by", "Bob", "--versions")
                self.assertEqual(self.run_command(*by_bob, "~1.4")[0], first)
                self.run_command(*by_ann, "--versions", "~1.4")
                self.assertEqual(self.run_command(*by_bob, "~1.5")[0], minor)
                self.assertEqual(self.run_command(*by_bob, "~2.0")[0], major)

    def test_the_level(self):
        self.assertEqual(depbook.CONFIG["approvers_decide"], "new")
        self.says(depbook.UNSURE, "takes one of none, new, major, all", "config", "approvers_decide=some")

    def test_major_versions(self):
        for spec, expected in [
            ("~1.4", (1, 1)),
            ("^0.4", (0, 0)),
            ("1.4.1", (1, 1)),
            ("[1.0,3.0)", (1, 2)),
            ("[1.0,3.0]", (1, 3)),
            (">=1.5,<3", (1, 2)),
            (">=1.5,<3.1", (1, 3)),
            (">=1.5", None),
            ("<3", None),
            ("0" * 39 + "a", None),
        ]:
            self.assertEqual(depbook.majors(spec), expected, spec)
        self.assertTrue(depbook.is_known_major("~1.5", ["^1.4"]))
        self.assertFalse(depbook.is_known_major(">=1.5", ["^1.4"]))
        self.assertTrue(depbook.is_known_major(">=1.5", [">=1.5"]))

    def test_more_folders_go_back_to_the_approver(self):
        for name in ("docs", "app"):
            (self.project.parent / name).mkdir()
        self.decide()
        self.run_command("config", "approvers=npm:Ann")
        by_ann = ("approve", "npm:a", "--by", "Ann", "--link", "https://x/1")
        by_bob = ("approve", "npm:a", "--by", "Bob")
        self.run_command(*by_ann, "--versions", "~1.4")
        self.run_command("limit", "npm:a", "~1.4", "docs")  # narrower than her yes
        self.assertIn('status = "approved"', self.run_command("limit", "npm:a", "~1.4", "docs")[1])
        self.assertIn('status = "proposed"', self.run_command("limit", "npm:a", "~1.4", "app")[1])
        self.assertEqual(self.run_command(*by_bob)[0], depbook.OK)
        self.run_command(*by_ann)
        self.assertIn('status = "proposed"', self.run_command("limit", "npm:a", "~1.4", "app", "docs")[1])
        self.says(depbook.UNSURE, "only Ann approves npm: packages for more folders", *by_bob)
        self.run_command("limit", "npm:a", "~1.4", "--drop")
        self.says(depbook.UNSURE, "for more folders", *by_bob)
        self.run_command("set", "npm:a", "versions=~1.5")
        self.says(depbook.UNSURE, "for more folders", *by_bob)
        self.run_command("limit", "npm:a", "~1.5", "app")
        self.assertEqual(self.run_command(*by_bob)[0], depbook.OK)

    def test_a_yes_from_before_the_levels(self):
        self.decide()
        self.run_command("config", "approvers=npm:Ann")
        self.run_command("approve", "npm:a", "--by", "Ann", "--link", "https://x/1")
        path = self.project / "decisions/npm/a.md"
        header, _, body = path.read_text("utf-8").partition("[first]")
        path.write_text(f"{header}+++{body.partition('+++')[2]}", "utf-8")
        self.assertNotIn("first", path.read_text("utf-8"))
        self.run_command("set", "npm:a", "versions=~2.0")
        self.assertEqual(self.run_command("approve", "npm:a", "--by", "Bob")[0], depbook.OK)

    def test_where_it_came_from(self):
        self.decide()
        self.run_command("config", "require_origin=true")
        self.says(depbook.NO, "nobody wrote down who brought it in", "lint")
        self.run_command("origin", "npm:a", "added", "--by", "Ann", "--date", "2026-01-02", "--why", "charts")
        self.assertNotIn("brought it in", self.run_command("lint")[1])
        self.says(
            depbook.OK,
            '"from" = "1.4.0"',
            *["origin", "npm:a", "updated", "--by", "Bob", "--from", "1.4.0", "--to", "1.4.1", "--why", "fix"],
        )
        self.lock(a="1.4.2")
        self.says(depbook.OK, "last recorded update is to 1.4.1, and the project uses 1.4.2", "audit")

    def test_what_it_is_held_for(self):
        self.decide()
        self.run_command("set", "npm:a", "via=npm:parent@5.0.0", "via=npm:gone")
        self.lock(a="1.4.1", parent="5.0.0")
        output = self.run_command("audit")[1]
        self.assertNotIn("npm/parent", output)
        self.assertIn("because of npm/gone, which nothing uses any more", output)
        self.lock(a="1.4.1", parent="5.1.0")
        self.says(depbook.OK, "npm/parent@5.0.0, which is now 5.1.0: is it still needed?", "audit")

    def test_lint_reads_the_new_fields(self):
        self.decide(
            DECISION.replace(
                "+++\nSecret",
                'via = ["a"]\n[only]\n"~9" = ["x"]\n"~1.4.0" = []\n[pinned]\n"f" = { x = "1" }\n[added]\n"who" = "x"\n+++\nSecret',
            )
        )
        output = self.run_command("lint")[1]
        for text in (
            "via: Not a package",
            "only: ~9 is none",
            "only ~1.4.0: needs",
            "pinned f: needs",
            "added: who is",
        ):
            self.assertIn(text, output)


# Only the helpers are wanted, or every usage test would run twice
for name in [name for name in dir(UsageTest) if name.startswith("test_")]:
    setattr(Decisions, name, None)
del UsageTest
