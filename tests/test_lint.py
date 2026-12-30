# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""lint: the files of .depbook themselves."""

import depbook
from tests.support import DECISION, ProjectTest


class Lint(ProjectTest):
    def setUp(self):
        super().setUp()
        self.decide()
        depbook.write(self.ours(), '+++\nlicense = "MIT"\n+++\nPublic\n')

    def problems(self):
        code, output = self.run_command("lint")
        self.assertEqual(code, depbook.NO, output)
        return output

    def test_in_order(self):
        self.assertEqual(self.run_command("lint")[0], depbook.OK)

    def test_decisions(self):
        for text, expected in {
            "no header": "no +++ header",
            DECISION.replace("scope", "scop"): "scop is unknown",
            DECISION.replace('"approved"', "3"): "status is of the wrong type",
            DECISION.replace("approved", "aproved"): "status aproved is none of",
            DECISION.replace("~1.4.0", "~=1.4"): "can't read the range ~=1.4",
            DECISION.replace("~1.4.0", "1.4.x"): "can't read the range 1.4.x",
            DECISION.replace("Secret reason", "TODO: why"): "approved with a TODO or FIXME left in its decision",
            DECISION + "<<<<<<< ours\n": "an unfinished merge",
            DECISION.replace("26\n+++", '26\n[remind]\nsoon = "x"\n+++'): "remind: soon is not a date",
        }.items():
            self.decide(text)
            self.assertIn(expected, self.problems())

    def test_accepted_versions(self):
        for versions, expected in {
            '["1.4.1", "~1.5"]': depbook.OK,
            '"1.4.1"': depbook.NO,
            "[]": depbook.NO,
            '["1.4.x"]': depbook.NO,
        }.items():
            terms = f'26\n[accepted]\nGHSA-1 = {{ reason = "why", versions = {versions} }}\n+++'
            self.decide(DECISION.replace("26\n+++", terms))
            self.assertEqual(self.run_command("lint")[0], expected, versions)

    def test_facts(self):
        depbook.write(self.ours(), "+++\n+++\nAPP-123 and ghp_" + "a" * 36)
        self.run_command("config", r"private_words=APP-\d+")
        output = self.problems()
        for expected in ("have APP-123", "a password, a token or a key", "approved without a license"):
            self.assertIn(expected, output)
        self.ours().unlink()
        self.assertIn("no facts on it", self.problems())
        depbook.write(self.ours("pypi/A_b"), "+++\n+++\n")
        self.assertIn("commands look for it in pypi/a-b.md", self.problems())

    def test_licenses(self):
        self.run_command("config", "licenses=MIT", "licenses=Zlib")
        for text, allowed in {
            "MIT": True,
            "GPL-3.0-only": False,
            "MIT OR GPL-3.0-only": True,
            "(MIT AND Zlib)": True,
            "MIT AND GPL-3.0-only": False,
        }.items():
            depbook.write(self.ours(), f'+++\nlicense = "{text}"\n+++\n')
            self.assertEqual(self.run_command("lint")[0], depbook.OK if allowed else depbook.NO, text)
