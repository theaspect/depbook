# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""The wheel and its way to PyPI."""

import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import depbook
import release

CI = {
    "ACTIONS_ID_TOKEN_REQUEST_URL": "https://github.example/id?v=1",
    "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "runner",
    "GITHUB_REF_NAME": f"v{release.VERSION}",
}


class Release(unittest.TestCase):
    def test_the_wheel_has_what_install_copies(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        with zipfile.ZipFile(Path(folder.name) / release.build_wheel(folder.name)) as wheel:
            names = {name for name in wheel.namelist() if ".dist-info/" not in name}
        self.assertEqual(names, {"depbook/__init__.py", *(f"depbook/{name}" for name in depbook.TOOL)})

    def test_the_script_knows_its_version(self):
        self.assertEqual(depbook.VERSION, release.VERSION)
        self.assertRegex(depbook.version_text(), r"^depbook \S+, git blob [0-9a-f]{12}$")

    def test_the_changelog_has_this_version(self):
        self.assertTrue(release.notes(release.VERSION))
        self.assertNotIn("\n## ", release.notes("0.7.0"))
        with self.assertRaises(SystemExit):
            release.notes("0.0")

    def test_ci_swaps_its_identity_for_a_token(self):
        asked = []

        def urlopen(request, timeout):
            asked.append(request)
            answer = {"value": "identity"} if "github.example" in request.full_url else {"token": "pypi-short-lived"}
            return io.BytesIO(json.dumps(answer).encode())

        with mock.patch.dict(os.environ, CI), mock.patch("urllib.request.urlopen", urlopen):
            self.assertEqual(release.find_token(), "pypi-short-lived")
        self.assertEqual(asked[0].full_url, "https://github.example/id?v=1&audience=pypi")
        self.assertEqual(asked[0].get_header("Authorization"), "Bearer runner")
        self.assertEqual(json.loads(asked[1].data), {"token": "identity"})
        self.assertIsNone(asked[1].get_header("Authorization"))  # PyPI never sees the runner's token

    def test_ci_refuses_a_tag_of_another_version(self):
        with mock.patch.dict(os.environ, CI | {"GITHUB_REF_NAME": "v99"}), self.assertRaises(SystemExit):
            release.find_token()
