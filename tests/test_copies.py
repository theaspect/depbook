# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""Files copied into a project: their advisories, whether they are the published ones, and which nobody pinned."""

import base64
import gzip
import hashlib
import io
import json
import tarfile
import zipfile
from unittest import mock

import depbook
from tests.support import BOOK, DECISION, ProjectTest, osv_advisory

LIBRARY = "/*! a v1.4.1 | (c) O */\n" + "".join(f"line {number}\n" for number in range(20))


def packed(files):
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz") as archive:
        for name, text in files.items():
            about = tarfile.TarInfo(name)
            about.size = len(text.encode())
            archive.addfile(about, io.BytesIO(text.encode()))
    return raw.getvalue()


class Copies(ProjectTest):
    def setUp(self):
        super().setUp()
        self.file = self.project.parent / "web/a.js"
        depbook.write(self.file, LIBRARY)

    def approve(self, *versions, name="npm/a"):
        self.decide(DECISION.replace('"~1.4.0"', ", ".join(f'"{each}"' for each in versions)), name)

    def used(self, *more):
        return self.run_command("advisories", "--used", *more)

    # --- in use

    def test_a_copied_file_is_in_use(self):
        self.approve("1.4.1")
        depbook.write(self.ours(), BOOK)
        self.run_command("pin", "npm:a", "web/a.js")
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1")]
        code, output = self.used()
        self.assertEqual(code, depbook.NO)
        self.assertIn("used in: web/a.js", output)
        self.assertIn("GHSA-1", output)
        self.assertIn("Advisories: 1. Answered: 0, open: 1", output)
        self.assertIn("(published 2026-01-01)", output)

        self.run_command("accept", "npm:a", "GHSA-1", "never called", "--in", "web")
        self.assertEqual(self.used()[0], depbook.OK)
        self.assertIn("Answered: 1, open: 0", self.used()[1])
        self.assertEqual(self.run_command("advisories", "npm:a@1.4.1")[0], depbook.OK)  # by name as well
        self.assertEqual(self.used("--in", "web")[0], depbook.OK)

        # Also used elsewhere: then it isn't accepted there
        lock = {"packages": {"node_modules/a": {"version": "1.4.1"}}}
        depbook.write(self.project.parent / "docs/package-lock.json", json.dumps(lock))
        self.assertEqual(self.run_command("advisories", "npm:a@1.4.1")[0], depbook.NO)
        self.assertEqual(self.used()[0], depbook.NO)

    def test_which_version_a_pin_has(self):
        for terms, specs, versions in (
            ({"sha256": "x"}, ["1.4.1"], {"1.4.1"}),
            ({"sha256": "x"}, ["1.4.1", "c" * 40], {"1.4.1"}),
            ({"sha256": "x"}, ["1.4.1", "1.5.0"], set()),
            ({"sha256": "x"}, ["~1.4.0"], set()),
            ({"sha256": "x"}, ["1.4.1", "~1.5.0"], set()),
            ({"sha256": "x", "version": "1.5.0"}, ["1.4.1", "1.5.0"], {"1.5.0"}),
            ({"text": "//cdn.x/a@1.4.1/a.js"}, ["1.4.1", "1.5.0"], {"1.4.1"}),
            ({"text": "a@1.4.10"}, ["1.4.1", "1.4.10"], {"1.4.10"}),
            ({"text": "/v1.4.7/a.js"}, ["~1.4.0"], {"1.4.7"}),
            ({"text": "node@sha256:ab"}, ["22.1", "sha256:ab"], {"sha256:ab"}),
            ({"text": "sha384-x"}, ["1.4.1"], set()),
        ):
            self.assertEqual(depbook.pinned_versions(terms, specs), versions, (terms, specs))

    def test_a_copy_of_an_unknown_version_is_not_clean(self):
        self.approve("1.4.1", "1.5.0")
        self.run_command("pin", "npm:a", "web/a.js")
        code, output = self.used()
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("web/a.js: nothing says which version of npm:a it has", output)

        depbook.write(self.ours(), BOOK)
        self.run_command("pin", "npm:a", "web/a.js", "--version", "1.5.0")
        self.assertEqual(depbook.header(self.project / "decisions/npm/a.md")["status"], "approved")  # the same content
        self.assertEqual(self.used()[0], depbook.OK)
        self.assertNotIn("nothing says", self.used()[1])
        self.assertEqual(self.run_command("audit")[0], depbook.OK)
        self.run_command("pin", "npm:a", "web/a.js", "--version", "1.6.0")
        code, output = self.run_command("audit")
        self.assertEqual(code, depbook.NO)
        self.assertIn("web/a.js holds 1.6.0. Not approved", output)

    def test_a_misspelled_version_is_not_clean(self):
        self.approve("9.9.9")
        self.run_command("pin", "npm:a", "web/a.js")
        self.sources["registry.npmjs.org"] = OSError("404")
        code, output = self.used()
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("no registry has 9.9.9", output)

    def test_what_has_no_source(self):
        self.approve("1.4.1", name="generic/a.js")
        self.run_command("pin", "generic:a.js", "web/a.js")
        self.assertEqual(self.used()[0], depbook.UNSURE)
        self.run_command("config", "warn_only=no-source")
        self.assertEqual(self.used()[0], depbook.OK)

        # Its facts may say where it is published. Then the entry's own answers still count
        depbook.write(self.ours("generic/a.js"), BOOK.replace("reviewed", 'package = "npm:a"\nreviewed'))
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1")]
        code, output = self.used()
        self.assertEqual(code, depbook.NO)
        self.assertIn("npm/a@1.4.1", output)
        self.run_command("accept", "generic:a.js", "GHSA-1", "never called", "--in", "web")
        self.assertEqual(self.used()[0], depbook.OK)

    def test_a_private_one_is_not_asked_about(self):
        self.approve("1.4.1", name="npm/@x/a")
        self.run_command("config", "private=npm:@x/*")
        self.run_command("pin", "npm:@x/a", "web/a.js")
        self.assertIn("Private", self.used()[1])
        self.assertEqual(self.asked, [])
        self.assertEqual(self.run_command("compare", "npm:@x/a", "web/a.js")[0], depbook.UNSURE)
        self.assertEqual(self.run_command("newest", "npm:@x/a")[0], depbook.UNSURE)
        self.assertEqual(self.asked, [])

    def test_an_entry_with_all_it_covers(self):
        self.decide(DECISION.replace("scope", 'covers = ["npm:@o/*"]\nscope').replace("~1.4.0", "1.4.1"))
        packages = {f"node_modules/{name}": {"version": "1.4.1"} for name in ("a", "@o/b", "c")}
        depbook.write(self.project.parent / "package-lock.json", json.dumps({"packages": packages}))
        self.assertIn("3 versions in use", self.used()[1])
        self.assertIn("2 versions in use", self.used("npm:a")[1])
        self.assertIn("It covers more packages", self.run_command("advisories", "npm:a@1.4.1")[1])
        self.assertEqual(self.used("npm:a@1.4.1")[0], depbook.UNSURE)
        self.assertEqual(self.used("npm:nobody")[0], depbook.UNSURE)

    # --- which nobody pinned

    def test_what_may_be_a_copy(self):
        for text, is_likely in (
            (LIBRARY, True),
            ("//     Underscore.js 1.8.3\n//     http://underscorejs.org\n", True),
            ("/**\n * @license Chart.js\n * @version 2.9.4\n */", True),
            ("/* Copyright 2026 Us. Licensed under the Apache License, Version 2.0 */", False),
            ("// SPDX-License-Identifier: Apache-2.0\n", False),
            ("// Our own menu\nconst version = '1.2.3'", False),
            ("/* See https://x.example/docs */", False),
        ):
            depbook.write(self.file, text)
            code, output = self.run_command("audit")
            self.assertEqual(code, depbook.OK)  # only a person can tell
            self.assertEqual("web/a.js may be somebody else's" in output, is_likely, text)

    def test_the_same_in_another_place(self):
        self.approve("1.4.1")
        depbook.write(self.project.parent / "old/copy.js", LIBRARY)
        depbook.write(self.project.parent / "conf/one.py", "x = '//cdn.x.example/a@1.4.1/a.js'")
        depbook.write(self.project.parent / "conf/two.py", "y = '//cdn.x.example/a@1.4.1/a.js'")
        self.run_command("pin", "npm:a", "web/a.js")
        self.run_command("pin", "npm:a", "conf/one.py", "//cdn.x.example/a@1.4.1/a.js")
        code, output = self.run_command("audit")
        self.assertEqual(code, depbook.OK)
        self.assertIn("old/copy.js is the same as a file that npm/a pins", output)
        self.assertIn("conf/two.py also has //cdn.x.example/a@1.4.1/a.js", output)
        self.assertNotIn("conf/one.py also", output)
        self.assertNotIn("web/a.js may be", output)

    def test_a_link_is_followed_and_said(self):
        self.approve("1.4.1")
        with mock.patch.object(depbook.Path, "is_symlink", return_value=True):
            self.assertIn("web/a.js is a link", self.run_command("pin", "npm:a", "web/a.js")[1])

    # --- the published one

    def publish(self, text, *versions, name="package/dist/a.js"):
        content = packed({"package/package.json": "{}", name: text, "package/other.js": "x"})
        digest = base64.b64encode(hashlib.sha512(content).digest()).decode()
        self.sources.pop("registry.npmjs.org", None)  # behind the archive: the first that fits answers
        document = {
            "time": {},
            "versions": {each: {} for each in versions or ("1.4.1",)},
            "dist": {"tarball": "https://registry.npmjs.org/a/-/a.tgz", "integrity": f"sha512-{digest}"},
        }
        self.sources = {**self.sources, ".tgz": content, "registry.npmjs.org": document}

    def compare(self, package="npm:a@1.4.1"):
        return self.run_command("compare", package, "web/a.js")

    def test_the_published_file(self):
        self.publish(LIBRARY)
        code, output = self.compare()
        self.assertEqual(code, depbook.OK)
        self.assertIn("web/a.js is the same as in npm:a@1.4.1. There: a.tgz: package/dist/a.js", output)
        self.file.write_bytes(b"\xef\xbb\xbf" + LIBRARY.replace("\n", " \r\n").encode() + b"//# sourceMappingURL=a.map")
        code, output = self.compare()
        self.assertEqual(code, depbook.OK)
        self.assertIn("but for line ends", output)

    def test_a_changed_file(self):
        self.publish(LIBRARY)
        long = "x" * 500
        depbook.write(self.file, LIBRARY.replace("line 7", f"{long}evil").replace("line 9\n", ""))
        code, output = self.compare()
        self.assertEqual(code, depbook.NO)
        self.assertIn("a patch, or tampering", output)
        self.assertIn("-9: line 7", output)
        self.assertIn("-11: line 9", output)
        self.assertNotIn("line 8\n", output)
        self.assertLess(max(map(len, output.splitlines())), 200)

        self.publish(long + "good" + long)  # one line: only the part that differs
        depbook.write(self.file, long + "evil" + long)
        self.assertIn("evil", self.compare()[1])

        depbook.write(self.file, "nothing like it")
        self.publish("x", name="package/b.js")
        self.assertEqual(self.compare()[0], depbook.UNSURE)
        self.sources[".tgz"] = b"another one"
        code, output = self.compare()
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("isn't what its registry's checksum says", output)

    def test_the_version_is_looked_for(self):
        self.publish(LIBRARY, "1.3.0", "1.4.1", "1.5.0")
        self.assertIn("npm:a@1.4.1", self.compare("npm:a")[1])  # the one its first line names comes first
        depbook.write(self.file, LIBRARY.replace("line 7", "patched"))
        code, output = self.compare("npm:a")
        self.assertEqual(code, depbook.NO)
        self.assertIn("in none of the 3 versions", output)
        self.assertIn("To see what differs: compare npm:a@", output)
        with mock.patch.object(depbook, "COMPARE_TRIES", 2):
            self.assertEqual(self.compare("npm:a")[0], depbook.UNSURE)
        self.sources["registry.npmjs.org"] = TimeoutError("slow")
        self.assertEqual(self.compare("npm:a")[0], depbook.UNSURE)

    def test_a_file_that_names_the_wrong_version(self):
        depbook.write(self.file, LIBRARY)
        found = {"verdict": "same", "published": "x", "lines": [], "alike": 1}

        def answer(ours, file, key, version, config, in_detail):
            return found | {"version": version, "verdict": "same" if version == "1.5.0" else "different"}

        self.publish(LIBRARY, "1.4.1", "1.5.0")
        with mock.patch.object(depbook, "compare_with", answer):
            self.assertIn(
                "web/a.js names 1.4.1 in its first lines, but isn't the file of that version", self.compare("npm:a")[1]
            )

    def test_a_pin_notes_the_comparison(self):
        self.approve("1.4.1", "1.5.0")
        self.publish(LIBRARY)
        self.assertEqual(self.run_command("pin", "npm:a", "web/a.js", "--compare")[0], depbook.OK)
        pinned = depbook.header(self.project / "decisions/npm/a.md")["pinned"]["web/a.js"]
        self.assertEqual((pinned["version"], pinned["compared"]), ("1.4.1", f"same, {depbook.today()}"))
        self.assertNotIn("pinned", self.run_command("lint")[1])
        self.assertEqual(self.run_command("pin", "npm:a", "web/a.js", "line 1", "--compare")[0], depbook.UNSURE)
        self.sources["registry.npmjs.org"] = TimeoutError("slow")
        self.assertIn("Not pinned", self.run_command("pin", "npm:a", "web/a.js", "--compare")[1])

    def test_archives_of_every_registry(self):
        wheel = io.BytesIO()
        with zipfile.ZipFile(wheel, "w") as archive:
            archive.writestr("a/static/a.js", LIBRARY)
        content = wheel.getvalue()
        digest = {"sha256": hashlib.sha256(content).hexdigest()}
        self.sources = {
            "a.whl": content,
            ".jar.sha1": hashlib.sha1(content).hexdigest(),
            ".jar": content,
            "/tarball/": packed({"o-a/a.js": LIBRARY}),
            "pypi.org/pypi": {"urls": [{"filename": "a.whl", "url": "https://files.x/a.whl", "digests": digest}]},
        }
        for package in ("pypi:a@1.4.1", "maven:g:a@1.4.1", "github:o/a@1.4.1"):
            self.assertEqual(self.compare(package)[0], depbook.OK, package)
        self.assertEqual(self.compare("generic:a@1.4.1")[0], depbook.UNSURE)
        self.file.write_bytes(content)  # a copied jar is the archive itself
        self.assertEqual(self.compare("maven:g:a@1.4.1")[0], depbook.OK)

    def test_an_archive_that_would_fill_the_memory(self):
        with mock.patch.object(depbook, "ARCHIVE_LIMIT", 1000):
            for content in (gzip.compress(b"0" * 5000), self.zipped("0" * 5000)):
                with self.assertRaisesRegex(ValueError, "too large"):
                    list(depbook.files_in(content))
        with self.assertRaisesRegex(ValueError, "neither https"):
            depbook.download("http://x/a.tgz", "sha512", "")

    def zipped(self, text):
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("a.js", text)
        return raw.getvalue()
