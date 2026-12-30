# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""Builds depbook's wheel and publishes it on PyPI, with the standard library alone.

    python release.py             build dist/depbook-<version>-py3-none-any.whl; nothing leaves this machine
    python release.py --publish   ... and upload it. .github/workflows/publish.yml runs this for a pushed version tag;
                                  elsewhere it asks for a PyPI token, or reads PYPI_TOKEN
    python release.py --notes [version]
                                  print what CHANGELOG.md says about it, for the release on GitHub

It is also the build backend pyproject.toml names, so `pip install .` works without downloading a build tool.
"""

import base64
import email
import getpass
import hashlib
import json
import os
import re
import subprocess
import sys
import tomllib
import typing
import urllib.error
import urllib.request
import uuid
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
NAME, VERSION = PROJECT["name"], PROJECT["version"]
INFO = f"{NAME}-{VERSION}.dist-info"
UPLOAD = "https://upload.pypi.org/legacy/"
MINT = "https://pypi.org/_/oidc/mint-token"


def text_of(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")  # universal newlines, so every checkout builds the same bytes


def metadata() -> str:
    lines = [
        "Metadata-Version: 2.4",
        f"Name: {NAME}",
        f"Version: {VERSION}",
        f"Summary: {PROJECT['description']}",
        f"License-Expression: {PROJECT['license']}",
        "License-File: LICENSE",
        f"Requires-Python: {PROJECT['requires-python']}",
        f"Keywords: {','.join(PROJECT['keywords'])}",
        *(f"Project-URL: {label}, {url}" for label, url in PROJECT["urls"].items()),
        "Description-Content-Type: text/markdown",
    ]
    return "\n".join(lines) + "\n\n" + text_of(PROJECT["readme"])


def build_wheel(wheel_directory: str | Path, config_settings: object = None, metadata_directory: object = None) -> str:
    """The build backend's one required hook (PEP 517)."""
    scripts = "".join(f"{command} = {target}\n" for command, target in PROJECT["scripts"].items())
    files = {
        f"{NAME}/__init__.py": "",
        # Beside each other, where the install command looks for them
        **{f"{NAME}/{name}": text_of(name) for name in ("depbook.py", "SKILL.md", "LICENSE")},
        f"{INFO}/licenses/LICENSE": text_of("LICENSE"),
        f"{INFO}/METADATA": metadata(),
        f"{INFO}/WHEEL": "Wheel-Version: 1.0\nGenerator: depbook release.py\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        f"{INFO}/entry_points.txt": f"[console_scripts]\n{scripts}",
    }
    record = ""
    for name, text in files.items():
        data = text.encode()
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        record += f"{name},sha256={digest},{len(data)}\n"
    files[f"{INFO}/RECORD"] = f"{record}{INFO}/RECORD,,\n"

    wheel = Path(wheel_directory) / f"{NAME}-{VERSION}-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            member = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))  # a fixed date: the same source, the same wheel
            member.compress_type = zipfile.ZIP_DEFLATED
            member.external_attr = 0o644 << 16
            archive.writestr(member, text.encode())
    return wheel.name


def form(wheel: Path) -> tuple[bytes, str]:
    """What PyPI's upload wants: the metadata as fields, then the file."""
    known = email.message_from_string(metadata())
    fields = [
        (":action", "file_upload"),
        ("protocol_version", "1"),
        ("filetype", "bdist_wheel"),
        ("pyversion", "py3"),
        ("sha256_digest", hashlib.sha256(wheel.read_bytes()).hexdigest()),
        ("description", known.get_payload()),
    ]
    fields += [(name.lower().replace("-", "_"), value) for name, value in known.items() if name != "Project-URL"]
    fields += [("project_urls", value) for value in known.get_all("Project-URL", [])]
    boundary = uuid.uuid4().hex
    body = b"".join(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        for name, value in fields
    )
    body += (
        f'--{boundary}\r\nContent-Disposition: form-data; name="content"; filename="{wheel.name}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode() + wheel.read_bytes()
    return body + f"\r\n--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def find_token() -> str:
    """In CI, a token for the next few minutes: GitHub says which workflow this is, and PyPI trusts that one."""
    url = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL")
    if not url:
        return os.environ.get("PYPI_TOKEN") or getpass.getpass("PyPI token (hidden): ")
    tag = os.environ.get("GITHUB_REF_NAME")
    if tag != f"v{VERSION}":
        sys.exit(f"The tag is {tag}, but pyproject.toml says {VERSION}")
    runner = os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]
    identity = ask(urllib.request.Request(f"{url}&audience=pypi", headers={"Authorization": f"Bearer {runner}"}))
    body = json.dumps({"token": identity["value"]}).encode()
    return ask(urllib.request.Request(MINT, body, {"Content-Type": "application/json"}))["token"]


def ask(request: urllib.request.Request) -> typing.Any:
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        sys.exit(f"No token: {error.code} {error.reason}\n{error.read().decode(errors='replace')[:1000]}")


def publish(wheel: Path) -> None:
    changed = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, check=True)
    if changed.stdout:
        sys.exit("Commit first: a release is a commit, and PyPI never takes the same version twice")
    token = find_token()
    body, content_type = form(wheel)
    credentials = base64.b64encode(f"__token__:{token.strip()}".encode()).decode()
    request = urllib.request.Request(
        UPLOAD, body, {"Content-Type": content_type, "Authorization": f"Basic {credentials}"}
    )
    try:
        with urllib.request.urlopen(request, timeout=60):
            print(f"Published https://pypi.org/project/{NAME}/{VERSION}/")
    except urllib.error.HTTPError as error:
        sys.exit(f"PyPI refused: {error.code} {error.reason}\n{error.read().decode(errors='replace')[:1000]}")


def notes(version: str) -> str:
    part = re.search(rf"^## {re.escape(version)}\n(.*?)(?=^## |\Z)", text_of("CHANGELOG.md"), re.MULTILINE | re.DOTALL)
    if not part:
        sys.exit(f"CHANGELOG.md says nothing about {version}")
    return part[1].strip()


def main() -> None:
    if sys.argv[1:2] == ["--notes"] and len(sys.argv) < 4:
        print(notes((sys.argv[2:] or [VERSION])[0]))
        return
    if sys.argv[1:] not in ([], ["--publish"]):
        sys.exit(__doc__)
    folder = ROOT / "dist"
    folder.mkdir(exist_ok=True)
    wheel = folder / build_wheel(folder)
    print(f"Built {wheel}")
    if sys.argv[1:]:
        publish(wheel)


if __name__ == "__main__":
    main()
