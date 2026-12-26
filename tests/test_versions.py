# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""Package names and version ranges."""

import unittest

import depbook


class Packages(unittest.TestCase):
    def test_names(self):
        for text, expected in {
            "npm:vite@7.3.8": ("npm/vite", "7.3.8"),
            "npm:@types/react@19.3.0": ("npm/@types/react", "19.3.0"),
            "npm:@types/react": ("npm/@types/react", None),
            "maven:io.netty:netty-bom@4.1.142.Final": ("maven/io.netty/netty-bom", "4.1.142.Final"),
            "pypi:Typing_Extensions": ("pypi/typing-extensions", None),
        }.items():
            self.assertEqual(depbook.parse_package(text), expected)

    def test_rejects_what_could_leave_the_book(self):
        for text in ("vite", "npm:", "npm:../../x", "npm:/etc/x", "npm:a\\b", "npm:vite@", "npm:a//b"):
            with self.assertRaises(depbook.DepbookError, msg=text):
                depbook.parse_package(text)


class Ranges(unittest.TestCase):
    def test_in_range(self):
        for version, spec, expected in [
            ("2.19.5", "[2.19.0, 2.20)", True),
            ("2.20.0", "[2.19.0, 2.20)", False),
            ("2.20", "[2.19.0, 2.20]", True),
            ("4.1.142.Final", "[4.1.137.Final, 4.2)", True),
            ("9.0", "[2,)", True),
            ("1.4.9", "~1.4.0", True),
            ("1.5.0", "~1.4.0", False),
            ("1.9.0", "^1.4.0", True),
            ("2.0.0", "^1.4.0", False),
            ("0.9.0", "^0.8.3", False),
            ("0.0.4", "^0.0.3", False),
            ("1.4.7", ">=1.4,<1.5", True),
            ("1.10", ">=1.4,<1.5", False),
            ("7.3.8", "7.3.8", True),
            ("7.3.80", "7.3.8", False),
            ("sha256:ab", "sha256:ab", True),
            # As GitHub's advisories write them
            ("4.1.100.Final", "<=4.1.141.Final", True),
            ("40.0.0", "< v40.2.3", True),
            ("1.2.3", "= 1.2.3", True),
            ("2.8.0", ">=2.7.0 <=2.9.16", True),
            ("7.3.8", ">=2.7.0 <=2.9.16", False),
            ("4.1.100.Final", "4.1.91.Final =< 4.1.117.Final", None),
            ("7.3.8", "8.4.0-beta.1", False),
            ("7.3.8", ">= 8.0.0-rc1, < 8.2", False),
            # Tags that count builds, such as llama.cpp's
            ("b12870", "< b7824", False),
            ("b7823", "< b7824", True),
            ("b12870", "[b12870, b13000)", True),
            ("b7824", "< 8000", None),
            ("b7824", "< r8000", None),
            ("b782412", "< b7824", None),
            # We don't guess
            ("1.5.0-rc1", "~1.4.0", None),
            ("1.5.0", "< 1.5.0-rc1", None),
            ("1.4.1", "~=1.4", None),
            ("1.4.1", "whatever", None),
            ("4.1.5", "4.1.x", None),
            ("4.1.5", "", None),
            ("135286a7b3", ">= 1.0", None),
        ]:
            self.assertIs(depbook.in_range(version, spec), expected, f"{version} in {spec}")
