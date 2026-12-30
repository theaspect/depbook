# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""The workflow that SKILL.md recommends is the one depbook runs on itself."""

import re
import unittest
from pathlib import Path

import depbook

ROOT = Path(__file__).resolve().parent.parent


class Workflow(unittest.TestCase):
    def test_depbook_runs_its_own_sample(self):
        skill = depbook.read(ROOT / "SKILL.md")
        sample = re.search(r"```yaml\n(name: Dependencies\n.*?)```", skill, re.DOTALL)[1]
        ours = depbook.read(ROOT / ".github/workflows/dependencies.yml")
        ours = re.sub(r"\A(#.*\n)+", "", ours)
        ours = re.sub(r"@[0-9a-f]{40} # v[\d.]+", "@<approved commit> # <its version>", ours)
        self.assertEqual(sample.replace(f"{depbook.TOOL_FOLDER}/depbook.py", "depbook.py"), ours)
