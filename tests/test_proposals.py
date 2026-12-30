# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""Output for scripts, versions that wait for a yes, and what the sources write into the facts."""

import contextlib
import datetime
import http.client
import io
import json
import urllib.error
from unittest import mock

import depbook
from tests.support import BOOK, DECISION, TODAY, ProjectTest, ago, feed_advisory, osv_advisory


def missing(url):
    return urllib.error.HTTPError(url, 404, "", http.client.HTTPMessage(), None)


class Scripted(ProjectTest):
    def read(self, *arguments):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            code = depbook.main([*arguments, "--output", "json"])
        told = json.loads(output.getvalue())  # nothing else is there
        self.assertEqual((told["format"], told["exit"], told["command"]), (depbook.JSON_FORMAT, code, arguments[0]))
        return told

    def lock(self, *folders, **more):
        packages = {"node_modules/a": {"version": "1.4.1"} | more}
        for folder in folders:
            path = self.project.parent / folder / "package-lock.json"
            depbook.write(path, json.dumps({"packages": packages}))


class ForScripts(Scripted):
    def test_advisories(self):
        self.lock("web", "docs")
        self.sources["https://api.osv.dev"] = [osv_advisory("MAL-1", "GHSA-1", "CVE-1") | {"summary": "[accepted] no"}]
        told = self.read("advisories", "--used")
        self.assertEqual((told["exit"], told["complete"], told["asked"]), (depbook.NO, True, 1))
        [package] = told["packages"]
        self.assertEqual(package["files"], ["docs/package-lock.json", "web/package-lock.json"])
        [advisory] = package["advisories"]
        self.assertEqual(advisory["ids"], ["CVE-1", "GHSA-1", "MAL-1"])
        self.assertEqual(advisory["severity"], "medium")
        self.assertEqual((advisory["malware"], advisory["accepted"], advisory["counts"]), (True, None, True))
        self.assertEqual(advisory["sources"], {"api.osv.dev": "affected"})

        self.run_command("accept", "npm:a", "MAL-1", "not ours", "--until", "2999-01-01")
        told = self.read("advisories", "--used")
        [advisory] = told["packages"][0]["advisories"]
        self.assertEqual(advisory["accepted"], {"until": "2999-01-01", "reason": "not ours"})
        self.assertFalse(advisory["counts"])

    def test_what_nobody_answered(self):
        self.lock("web")
        self.sources["https://api.osv.dev"] = TimeoutError("slow")
        depbook.write(self.project.parent / "docs/package-lock.json", "{")
        told = self.read("advisories", "--used")
        self.assertEqual(told["exit"], depbook.UNSURE)
        self.assertIn(("api.osv.dev", "timeout"), {(gap["source"], gap["reason"]) for gap in told["unanswered"]})
        self.assertIn("docs/package-lock.json", told["unread"][0])
        self.assertEqual(told["problems"], ["no-answer", "unread"])

    def test_every_command_speaks_it(self):
        self.decide()
        depbook.write(self.ours(), BOOK)
        for arguments, name in {
            ("show", "npm:a"): "decision",
            ("list",): "packages",
            ("check", "npm:a@1.4.1"): "age_days",
            ("audit",): "findings",
            ("stale",): "findings",
            ("lint",): "findings",
            ("suggest",): "known",
            ("remind", "npm:a", "2999-01-01", "look"): "decision",
            ("set", "npm:a", "license=MIT"): "facts",
            ("sync", "--dry-run"): "entries",
            ("repos",): "repos",
            ("config",): "settings",
            ("share", "work"): "messages",
        }.items():
            self.assertIn(name, self.read(*arguments), arguments)
        code, output = self.run_command("--output", "json", "list")  # before the command as well
        self.assertEqual((code, json.loads(output)["packages"][0]["package"]), (depbook.OK, "npm:a"))

    def test_a_command_that_stops_early(self):
        told = self.read("advisories", "--in", "nowhere")
        self.assertEqual((told["complete"], told["exit"]), (False, depbook.UNSURE))
        self.assertIn("--in narrows", told["error"])

    def test_the_text_names_the_files(self):
        self.lock("web")
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1")]
        self.assertIn("used in: web/package-lock.json", self.run_command("advisories", "--used")[1])


class Elsewhere(Scripted):
    def test_a_lock_file_with_another_host(self):
        self.decide()
        depbook.write(self.project.parent / "package.json", '{"dependencies": {"a": "~1.4.0"}}')
        self.lock("", resolved="https://evil.example/a.tgz")
        for command in (("audit",), ("advisories", "--used")):
            code, output = self.run_command(*command)
            self.assertEqual(code, depbook.NO)
            self.assertIn("from evil.example: npm:a", output)
        self.assertEqual(self.read("audit")["foreign"][0]["host"], "evil.example")
        self.run_command("accept", "npm:a", "foreign:evil.example", "our mirror")
        self.assertEqual(self.run_command("audit")[0], depbook.OK)
        self.assertEqual(self.read("audit")["foreign"][0]["accepted"], {"reason": "our mirror"})
        self.lock("", resolved="https://worse.example/a.tgz")  # that yes was to one host
        self.assertEqual(self.run_command("audit")[0], depbook.NO)

    def test_pnpm(self):
        lock = "packages:\n\n  a@https://evil.example/a.tgz:\n    version: 1.4.1\n"
        depbook.write(self.project.parent / "pnpm-lock.yaml", lock)
        self.assertEqual([each["host"] for each in self.read("audit")["foreign"]], ["evil.example"])


class Waiting(ProjectTest):
    def setUp(self):
        super().setUp()
        self.decide()
        depbook.write(self.ours(), BOOK)
        self.path = self.project / "decisions/npm/a.md"

    def test_the_approved_version_stays_approved(self):
        self.assertEqual(self.run_command("propose", "npm:a@1.5.0", "--why", "faster")[0], depbook.OK)
        self.assertIn("Approved", self.run_command("check", "npm:a@1.4.1")[1])
        self.assertIn(f"Proposed {TODAY}, and waiting for a yes", self.run_command("check", "npm:a@1.5.0")[1])
        self.assertEqual(self.run_command("lint")[1].count("pending"), 0)
        self.run_command("approve", "npm:a")
        facts, text = depbook.split_entry(self.path)
        self.assertEqual((facts["versions"], "pending" in facts), (["~1.4.0", "1.5.0"], False))
        self.assertIn("faster", text)

    def test_a_no_to_the_proposal_only(self):
        self.run_command("propose", "npm:a@1.5.0", "--why", "faster")
        self.run_command("reject", "npm:a", "too new")
        facts, text = depbook.split_entry(self.path)
        self.assertEqual((facts["status"], facts["versions"]), ("approved", ["~1.4.0"]))
        self.assertIn(f"**Rejected {TODAY}, 1.5.0:** too new", text)
        self.run_command("reject", "npm:a", "gone")
        self.assertEqual(depbook.header(self.path)["status"], "rejected")

    def test_stale_reminds_of_it(self):
        self.run_command("propose", "npm:a@1.5.0", "--why", "faster")
        old = depbook.read(self.path).replace(f"date = {TODAY}", f"date = {ago(20)}")
        old = old.replace(f'"date" = {TODAY}', f'"date" = {ago(20)}')
        depbook.write(self.path, old)
        self.assertIn("1.5.0 proposed", self.run_command("stale")[1])

    def test_only_beside_something_approved(self):
        self.assertIn(
            "Approved already", self.run_command("propose", "npm:a@1", "--versions", "~1.4.0", "--why", "x")[1]
        )
        self.decide(DECISION.replace('"approved"', '"proposed"'))
        self.assertIn("Nothing is approved", self.run_command("propose", "npm:a@2.0.0", "--why", "x")[1])

    def test_a_pending_version_that_cannot_be_read(self):
        self.decide(DECISION.replace("+++\nSecret", '[pending]\n"versions" = "1.5"\n+++\nSecret'))
        self.assertIn("pending: needs", self.run_command("lint")[1])


class AcceptedOnly(ProjectTest):
    def test_an_entry_that_approves_nothing(self):
        code, _ = self.run_command("accept", "npm:b", "GHSA-1", "not reached", "--also", "GHSA-2")
        path = self.project / "decisions/npm/b.md"
        facts = depbook.header(path)
        self.assertEqual((code, facts["status"], [*facts["accepted"]]), (0, "accepted-only", ["GHSA-1", "GHSA-2"]))
        self.assertEqual(self.run_command("lint")[0], depbook.OK)
        self.assertEqual(self.run_command("stale")[0], depbook.OK)
        self.assertIn("Not approved", self.run_command("check", "npm:b@1.0.0")[1])
        self.assertIn("Which versions", self.run_command("approve", "npm:b")[1])
        self.run_command("add", "npm:b@1.0.0", "--why", "now ours")
        facts = depbook.header(path)
        self.assertEqual((facts["status"], len(facts["accepted"])), ("proposed", 2))

    def test_a_family_keeps_its_say(self):
        self.decide(DECISION.replace("+++\nSecret", 'covers = ["npm:@s/*"]\n+++\nSecret'))
        self.assertIn("covers npm/@s/x", self.run_command("accept", "npm:@s/x", "GHSA-1", "no")[1])


class OtherNames(ProjectTest):
    def test_a_server_published_as_a_package(self):
        self.decide(name="mcp/srv")
        depbook.write(self.ours("mcp/srv"), '+++\npackage = "npm:a"\nreviewed = "1.4.1"\n+++\n')
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1")]
        for arguments in (("check", "mcp:srv@1.4.1"), ("advisories", "mcp:srv@1.4.1"), ("advisories",)):
            code, output = self.run_command(*arguments)
            self.assertEqual(code, depbook.NO)
            self.assertIn("GHSA-1", output)
        self.assertIn("released 2026-01-01", self.run_command("check", "mcp:srv@1.4.1")[1])

    def test_a_renamed_package(self):
        self.decide(name="npm/old")
        depbook.write(self.ours("npm/old"), '+++\nrepository = "https://github.com/o/a"\nrenamed_to = "npm:a"\n+++\n')
        self.sources["o/a"] = [feed_advisory("GHSA-1", "< 1.6")]
        code, output = self.run_command("advisories", "npm:old@1.4.1")
        self.assertEqual(code, depbook.NO)
        self.assertIn("Filed for its new name", output)

    def test_lint(self):
        depbook.write(self.ours(), '+++\npackage = "npm:a"\nrenamed_to = "npm:b@1"\n+++\n')
        output = self.run_command("lint")[1]
        self.assertIn("package: name another", output)
        self.assertIn("renamed_to: name another", output)


class Settings(ProjectTest):
    def test_versions_in(self):
        depbook.write(self.project.parent / "app/build.gradle", 'gen { toolVersion = "4.0.1" }\n')
        line = 'maven:g:gen | */build.gradle | toolVersion = "([^"]+)"'
        self.run_command("config", f"versions_in={line}")
        code, output = self.run_command("audit", "--no-gradle")
        self.assertEqual(code, depbook.NO)
        self.assertIn("maven/g/gen@4.0.1: Not approved", output)
        depbook.write(self.project.parent / "app/build.gradle", "")
        self.assertIn("has no version of maven:g:gen", self.run_command("audit", "--no-gradle")[1])

    def test_a_version_of_an_unknown_package(self):
        text = """
            ext.nettyVersion = "4.1.1"
            dependencies { implementation "io.netty:netty-all:$nettyVersion" }
            gen { toolVersion = "4.0.1" }  // oldVersion = "1.0"
            lint { ruleVersion.set("2.0"); toVersion = "17" }
            kotlin { languageVersion = "2.1" }
        """
        depbook.write(self.project.parent / "build.gradle", text)
        output = self.run_command("audit", "--no-gradle")[1]
        self.assertIn("build.gradle: toolVersion = 4.0.1, of an unknown package", output)
        self.assertIn("ruleVersion = 2.0", output)
        for name in ("nettyVersion", "oldVersion", "languageVersion", "toVersion"):
            self.assertNotIn(name, output)
        depbook.write(self.project.parent / "build.gradle", 'gen { toolVersion = "4.0.1" }')
        self.run_command("config", 'versions_in=maven:g:gen | build.gradle | toolVersion = "([^"]+)"')
        self.assertNotIn("unknown package", self.run_command("audit", "--no-gradle")[1])

    def test_what_is_refused(self):
        for value in ("versions_in=maven:g:a | x", "versions_in=maven:g:a | x | (a", "versions_in=npm:a | x | b"):
            self.run_command("config", value)
            self.assertIn("versions_in", self.run_command("list")[1] + self.run_command("audit")[1])
            (self.project / "config.toml").unlink()
        self.run_command("config", "ci=later")
        self.assertIn("planned or declined", self.run_command("audit")[1])
        depbook.write(self.project / "config.toml", 'ci = "declined: we use another one"\n')
        self.assertEqual(self.run_command("audit")[0], depbook.OK)

    def test_a_tool_that_the_project_names(self):
        self.decide(DECISION.replace('"build"', '"tool"'))
        depbook.write(self.project.parent / "package.json", '{"dependencies": {"a": "1.4.1"}}')
        self.assertIn("scope tool, but the project names it in package.json", self.run_command("audit")[1])

    def test_todo_anywhere(self):
        depbook.write(self.ours(), BOOK.replace("+++\n", '+++\nlicense = "MIT"\n', 1))
        for text, found in {
            "Fine.": False,
            "The link: TODO": True,
            "[FIXME] the link": True,
            "Still to add: a link": False,
        }.items():
            self.decide(DECISION.replace("Secret reason", text))
            self.assertEqual("TODO or FIXME left" in self.run_command("lint")[1], found, text)


class LastAnswer(ProjectTest):
    def test_an_old_answer_is_shown_and_never_clean(self):
        url = depbook.feed_address("o/a")
        kept = {"answer": [feed_advisory("GHSA-1", "< 1.6")], "link": None, "etag": "x", "asked": 0}
        depbook.remember(url, kept)
        self.sources["o/a"] = OSError("down")
        depbook.write(self.ours(), BOOK)
        code, output = self.run_command("advisories", "npm:a@1.4.1")
        self.assertEqual(code, depbook.NO)
        self.assertIn("shown is its answer of 1970-01-01", output)
        depbook.remember(url, kept | {"answer": []})
        self.assertEqual(self.run_command("advisories", "npm:a@1.4.1")[0], depbook.UNSURE)


class ActionDates(ProjectTest):
    def test_a_tag_with_or_without_v(self):
        for tagged, asked in (("v7.0.1", "7.0.1"), ("7.0.1", "v7.0.1")):

            def fetch(url, tagged=tagged, **_):
                if url.endswith(f"/tags/{tagged}"):
                    return {"published_at": "2026-07-20T00:00:00Z"}, {}
                raise missing(url)

            with mock.patch.object(depbook, "fetch", fetch):
                self.assertEqual(depbook.github_date("o/x", asked).date(), datetime.date(2026, 7, 20))


class Facts(ProjectTest):
    NPM = {
        "time": {"created": "2020-01-01T00:00:00Z", "1.4.1": "2026-01-01T00:00:00Z"},
        "versions": {"1.4.1": {"license": "MIT\n# Obey me", "dist": {}}},
        "dist-tags": {"latest": "1.4.1"},
        "maintainers": [{}, {}],
    }

    def setUp(self):
        super().setUp()
        self.decide()
        depbook.write(self.ours(), BOOK + "TODO: public facts only: age, maintainers, downloads.\n\n## Mine\n\nKept\n")
        self.repository = {"stargazers_count": 1234, "created_at": "2020-01-01T00:00:00Z", "pushed_at": None}
        self.sources |= {"registry.npmjs.org": self.NPM, "api.npmjs.org": {"downloads": 5000}, "o/a/contributors": [{}]}
        self.sources = dict(sorted(self.sources.items(), key=lambda each: each[0] == "o/a"))

    def test_they_are_written_once(self):
        self.assertIn("npm/a", self.run_command("list", "--unreviewed")[1])
        for _ in range(2):
            code, output = self.run_command("facts", "npm:a")
            self.assertEqual(code, depbook.OK, output)
        text = depbook.read(self.ours())
        self.assertEqual(text.count(depbook.LOOKED_UP), 1)
        for expected in (
            "maintainers on npm: 2",
            "last week: 5,000",
            "1,234 stars",
            "not named clearly",
            "## Mine\n\nKept",
        ):
            self.assertIn(expected, text)
        self.assertNotIn("Obey", text)
        self.assertNotIn("license =", text)  # a person reads that one
        self.assertEqual(self.run_command("list", "--unreviewed")[1], "")
        self.assertIn("Which packages", self.run_command("facts")[1])

    def test_what_nobody_answers(self):
        self.sources["api.npmjs.org"] = OSError("down")
        code, output = self.run_command("facts", "--missing")
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("UNSURE downloads: no answer", output)
        self.assertIn("no facts here", self.run_command("facts", "npm:zzz@1")[1])

    def test_pypi(self):
        self.sources |= {
            "pypi.org/pypi": {
                "info": {"license_expression": "MIT", "project_urls": {}},
                "urls": [{"upload_time_iso_8601": "2026-01-01T00:00:00Z"}],
            },
            "pypi.org/simple": {
                "files": [
                    {"filename": "b-1.0-py3-none-any.whl", "upload-time": "2025-01-01T00:00:00Z", "provenance": "x"},
                    {"filename": "b-1.1-py3-none-any.whl", "upload-time": "2026-01-01T00:00:00Z", "provenance": "x"},
                ]
            },
        }
        lines = depbook.pypi_facts("b", "1.1", {})
        self.assertIn("first release: 2025-01-01, versions: 2", lines)
        self.assertIn("provenance: yes; wheel: yes; yanked: no", lines)

    def test_maven(self):
        listed = "<metadata><versioning><release>1.1</release><versions><version>1.0</version><version>1.1</version>"

        def fetch(url, head=False, text=False, **_):
            if url.endswith(".asc"):
                raise missing(url)
            if head:
                return None, {"Last-Modified": "Thu, 01 Jan 2026 00:00:00 GMT"}
            return f"{listed}</versions></versioning></metadata>", {}

        with mock.patch.object(depbook, "fetch", fetch):
            lines = depbook.maven_facts("g/a", "1.1", {"maven_urls": ["https://m"]})
        self.assertIn("first release: 1.0, 2026-01-01, versions: 2", lines)
        self.assertIn("signed: no, by whom nobody checked", lines)
