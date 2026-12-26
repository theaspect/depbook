# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""Run: python -m unittest. No test touches the network."""
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import release

CI = {"ACTIONS_ID_TOKEN_REQUEST_URL": "https://github.example/id?v=1", "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "runner",
      "GITHUB_REF_NAME": f"v{release.VERSION}"}


class Release(unittest.TestCase):
    def test_the_wheel_has_what_install_copies(self):
        with tempfile.TemporaryDirectory() as folder:
            with zipfile.ZipFile(Path(folder) / release.build_wheel(folder)) as wheel:
                names = wheel.namelist()
        for name in ("depbook/depbook.py", "depbook/SKILL.md", "depbook/LICENSE"):
            self.assertIn(name, names)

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


if __name__ == "__main__":
    unittest.main()
