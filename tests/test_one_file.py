# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""A project gets one script, so that script may lean on nothing else."""

import ast
import sys
import unittest
from pathlib import Path

import depbook


class OneFile(unittest.TestCase):
    def test_it_imports_the_standard_library_alone(self):
        tree = ast.parse(depbook.read(Path(depbook.__file__)))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                names.add("." * node.level + (node.module or "").split(".")[0])
        self.assertEqual(names - sys.stdlib_module_names, set())

    def test_a_project_gets_one_script(self):
        self.assertEqual([name for name in depbook.TOOL if name.endswith(".py")], ["depbook.py"])
