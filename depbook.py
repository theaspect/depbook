# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""depbook: what we know about each dependency, and what each project decided about it.

In each project:  .depbook/book/npm/vite.md       facts, which other projects may take
                  .depbook/decisions/npm/vite.md  decisions, which never leave it
                  .depbook/config.toml            settings
In the home folder, ~/.depbook is one of:
                  a file                          the projects to watch for newer facts
                  a folder                        the same in repos.toml, and shared facts in <group>/book/npm/vite.md

Python 3.11+, standard library only. SKILL.md says how to use it.
"""

import argparse
import base64
import collections
import concurrent.futures
import contextlib
import copy
import datetime
import difflib
import email.utils
import fnmatch
import functools
import gzip
import hashlib
import html.parser
import http.client
import io
import itertools
import json
import os
import re
import shlex
import ssl
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import tomllib
import typing
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree
import zipfile
import zlib
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from pathlib import Path

OK, NO, UNSURE = 0, 1, 2  # exit codes; UNSURE is also argparse's code for a usage error
HERE = Path(__file__).resolve().parent
VERSION = "0.12.0"  # the same as in pyproject.toml, which projects don't get
TOOL = ("depbook.py", "SKILL.md", "LICENSE")  # what install and update copy into a project
TOOL_FOLDER = ".claude/skills/depbook"
GITHUB_API = "https://api.github.com/"
Table = dict[str, typing.Any]  # what TOML and JSON give
Keyed = tuple[str, str]  # a key and a version

# A project's settings, changed with the config command; its ecosystems are added to the ones here
CONFIG = {
    "group": "",  # such as work or personal: facts stay within the group
    "public": False,  # whether projects of other groups may take this one's facts
    "min_age_days": 14,  # a release waits this long: a hijacked one is usually caught within days
    "critical_age_days": 3,  # the shorter wait of a release that fixes a critical advisory
    "stale_days": 182,  # a package's facts are looked up again after this
    "proposed_days": 14,  # a proposal waits this long for a yes or a no
    "accept_warn_days": 7,  # stale names an acceptance this long before it ends
    "update_from": "theaspect/depbook",  # the GitHub repository update reads
    "osv_urls": ["https://api.osv.dev"],  # every one is asked; each must speak OSV's API
    # Our ecosystem -> OSV's name for it. No GitHub Actions: asked on 2026-12-26 about tj-actions/changed-files 45.0.7,
    # a hijacked release, OSV answered with nothing. The action's own feed has it
    "osv_ecosystems": {"npm": "npm", "maven": "Maven", "pypi": "PyPI"},
    "audit_ignore": [],  # files and folders whose dependencies aren't the project's, such as test fixtures
    "gradle_env": [],  # environment variables Gradle gets beside GRADLE_ENV, such as a private repository's password
    "gradle_runtime": [],  # Gradle configurations that get into the product, beside every runtimeClasspath
    "gradle_build": [],  # those that don't, beside BUILD_CONFIGURATIONS
    "gradle_gaps": [],  # of those that don't: where a dependency that Gradle can't resolve is only a note
    "gradle_plugins": {},  # a plugin's id -> the group:artifact it is decided under
    "maven_urls": ["https://repo1.maven.org/maven2", "https://plugins.gradle.org/m2"],  # asked in turn for dates
    # Where lock files may take npm packages from; a proxy of your own goes here
    "npm_urls": ["https://registry.npmjs.org", "https://registry.yarnpkg.com"],
    "abandoned_days": 730,  # check warns when nobody has pushed to the project's repository for this long
    "licenses": [],  # those lint allows; empty allows all
    "private_words": [],  # regular expressions lint looks for in facts, such as ticket numbers and project names
    "pin_actions": True,  # whether audit wants GitHub Actions pinned by commit
    "pin_images": True,  # whether audit wants Docker images pinned by digest
    "approvers": {},  # an ecosystem -> who alone may approve there, in writing
    "approvers_decide": "new",  # what the approver is asked about, one of LEVELS
    "require_origin": False,  # whether lint wants to know who brought in each approved package
    "private": [],  # packages of our own, as patterns: their names are never sent to a registry or an advisory source
    "min_severity": "",  # advisories below it are shown and don't count; empty counts all
    "versions_in": [],  # versions a build plugin takes as a setting: "maven:g:a | build.gradle | v = \"(.+?)\""
    "ci": "",  # planned or declined, and why, so that nobody offers a workflow again
    "warn_only": [],  # PROBLEMS that advisories and stale only warn about, instead of failing
}
SEVERITIES = ("low", "medium", "high", "critical")
LEVELS = ("none", "new", "major", "all")  # nothing, new packages, also new major versions, every version
# What advisories and stale can end with: the exit code, and what it means
PROBLEMS = {
    "affected": (NO, "a version in use has an advisory"),
    "stale": (NO, "something needs another look"),
    "unclear": (UNSURE, "an advisory may be about a version in use"),
    "no-answer": (UNSURE, "a source didn't answer"),
    "no-source": (UNSURE, "for a package no source is known"),
    "unread": (UNSURE, "not everything the project uses could be read"),
    "foreign": (NO, "a lock file takes a package from elsewhere than its registry"),
}
JSON_FORMAT = 1  # raised when a script that reads --json would misread the new one
VERDICTS = {True: "affected", False: "not affected", None: "can't tell"}

# What the set command may change, by the file it is in. A field's example value gives its type
FACT_FIELDS = {
    "repository": "",
    "registry": "",
    "feeds": [],
    "publisher": "",
    "license": "",
    "reviewed": "",
    "checked": datetime.date.min,
    "package": "",  # the npm: or pypi: package that an MCP server or a skill is published as
    "renamed_to": "",  # advisories may be filed under the new name only
}
DECISION_FIELDS = {"versions": [], "scope": "", "min_age_days": 0, "covers": [], "via": []}
DECISION_HEADER = DECISION_FIELDS | {
    "status": "",
    "date": datetime.date.min,
    "by": "",  # who said yes, and where it is written
    "link": "",
    "first": {},  # the approver's last yes, and to what: it outlives the yes of others to an update
    "accepted": {},
    "pending": {},  # PENDING_FIELDS: versions that wait for a yes, beside those approved
    "remind": {},
    "early": {},
    "only": {},  # a range of versions -> the folders and files it is approved for
    "pinned": {},  # a file -> PIN_FIELDS: its sha256, or the text it must hold
    "added": {},  # ORIGIN_FIELDS: who brought the package in
    "updated": {},  # and who last changed its version
}
ORIGIN_FIELDS = ("by", "date", "from", "to", "link", "why")
PIN_FIELDS = ("sha256", "text", "version", "compared")  # the last two: what it is a copy of, and what compare said
PENDING_FIELDS = {"versions": [], "date": datetime.date.min, "why": ""}
SCOPES = ("build", "tool", "temporary")
UNFINISHED = r"\b(TODO|FIXME)\b"  # the only marks for what is still open, so that lint finds each of them
ACCEPTED_ONLY = "accepted-only"  # the status of an entry that approves nothing and only holds what was accepted


class DepbookError(Exception):
    """A problem the user can fix; printed without a traceback."""


# --- Packages and files


def parse_package(text: str) -> tuple[str, str | None]:
    """'npm:vite@7.3.8' -> ('npm/vite', '7.3.8'); the version is None when there is none."""
    ecosystem, _, name = text.partition(":")
    at = name.rfind("@")
    version = None
    if at > 0:  # an @ at 0 is an npm scope
        name, version = name[:at], name[at + 1 :]
    ecosystem = ecosystem.lower()
    if ecosystem == "maven":
        name = name.replace(":", "/")
    if ecosystem == "pypi":
        name = re.sub(r"[-_.]+", "-", name).lower()
    key = f"{ecosystem}/{name}"
    parts = key.split("/")
    # Each part becomes a folder or file name, so nothing that could leave the book
    if len(parts) < 2 or version == "" or any(not re.fullmatch(r"@?\w[\w.+~-]*", part) for part in parts):
        raise DepbookError(
            f"Not a package: {text}. Write npm:vite, maven:group:artifact or pypi:ruff, "
            "with @version where one is needed"
        )
    return key, version


def parse_release(text: str) -> tuple[str, str]:
    key, version = parse_package(text)
    if not version:
        raise DepbookError(f"Which version? Write {text}@<version>")
    return key, version


def name_of(key: str) -> str:
    """The package's name as its registry and the advisories write it."""
    ecosystem, name = key.split("/", 1)
    return name.replace("/", ":") if ecosystem == "maven" else name


def entry(folder: Path, key: str) -> Path:
    return folder / f"{key}.md"


def keys(folder: Path) -> list[str]:
    return sorted(path.relative_to(folder).as_posix()[:-3] for path in folder.rglob("*.md"))


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")  # universal newlines, so CRLF checkouts compare equal


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def load_toml(path: Path, text: str | None = None) -> Table:
    try:
        return tomllib.loads(read(path) if text is None else text)
    except tomllib.TOMLDecodeError as error:
        raise DepbookError(f"{path}: {error}") from error


def dump_toml(facts: Table) -> str:
    """Tables last, one line per key, so each change is one line of a diff."""
    lines = [f"{name} = {toml_value(value)}" for name, value in facts.items() if not isinstance(value, dict)]
    for name, table in facts.items():
        if isinstance(table, dict) and table:
            lines += [f"[{name}]", *(f"{json.dumps(key)} = {toml_value(value)}" for key, value in table.items())]
    return "".join(f"{line}\n" for line in lines)


def toml_value(value: typing.Any) -> str:
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return f"[{', '.join(map(toml_value, value))}]"
    if isinstance(value, dict):
        return f"{{ {', '.join(f'{key} = {toml_value(each)}' for key, each in value.items())} }}"
    return str(value)  # numbers and dates


def split_entry(path: Path) -> tuple[Table, str]:
    """An entry's header, the TOML between its two +++ lines, and its text."""
    match = re.match(r"\+\+\+\n(.*?)^\+\+\+$\n?", read(path), re.DOTALL | re.MULTILINE)
    if not match:
        raise DepbookError(f"{path}: no +++ header")
    return load_toml(path, match[1]), read(path)[match.end() :]


def header(path: Path) -> Table:
    return split_entry(path)[0]


def write_entry(path: Path, facts: Table, text: str) -> None:
    write(path, f"+++\n{dump_toml(facts)}+++\n{text}")


def today() -> datetime.date:
    return datetime.date.today()


def parse_day(text: str) -> datetime.date:
    try:
        return today() if text == "today" else datetime.date.fromisoformat(text)
    except ValueError as error:
        raise DepbookError(f"Not a date: {text}. Write YYYY-MM-DD or today") from error


def parse_values(assignments: list[str], fields: Table) -> Table:
    """['license=MIT', 'versions=~1.2', 'versions=~2.0'] -> values of the fields' types; repeat a list's name."""
    values: Table = {}
    for assignment in assignments:
        name, equals, text = assignment.partition("=")
        if not equals or name not in fields:
            raise DepbookError(f"Not a setting: {assignment}. Write name=value, with one of: {', '.join(fields)}")
        kind = type(fields[name])
        if kind is list:
            values.setdefault(name, []).extend([text] if text else [])
        elif kind is dict:
            key, colon, value = text.partition(":")
            if not colon:
                raise DepbookError(f"Write {name}=<key>:<value>")
            values.setdefault(name, {})[key] = value
        elif kind is bool:
            if text not in ("true", "false"):
                raise DepbookError(f"{name} takes true or false, not {text}")
            values[name] = text == "true"
        elif kind is int:
            if not text.isdecimal():
                raise DepbookError(f"{name} takes a number, not {text}")
            values[name] = int(text)
        else:
            values[name] = parse_day(text) if kind is datetime.date else text
    return values


# --- Projects, and where facts come from


def nearest_project() -> Path | None:
    """The nearest .depbook folder, here or above. The home folder's is no project."""
    here = Path.cwd()
    for folder in (here, *here.parents):
        if (folder / ".depbook").is_dir() and (folder / ".depbook").resolve() != home().resolve():
            return folder / ".depbook"
    return None


def find_project() -> Path:
    project = nearest_project()
    if not project:
        raise DepbookError("No .depbook folder here or above. Run install <project> first")
    return project


def own_config(project: Path) -> Table:
    path = project / "config.toml"
    own = load_toml(path) if path.exists() else {}
    for name, value in own.items():
        if name not in CONFIG or type(value) is not type(CONFIG[name]):
            raise DepbookError(f"{path}: {name} is unknown or of the wrong type. Known: {', '.join(CONFIG)}")
    return own


def load_config(project: Path | None) -> Table:
    own = own_config(project) if project else {}
    for problem in own.get("warn_only", []):
        if problem not in PROBLEMS:
            raise DepbookError(f"warn_only takes {', '.join(PROBLEMS)}, not {problem}")
    if own.get("min_severity") and own["min_severity"] not in SEVERITIES:
        raise DepbookError(f"min_severity takes one of {', '.join(SEVERITIES)}, not {own['min_severity']}")
    if own.get("approvers_decide", "new") not in LEVELS:
        raise DepbookError(f"approvers_decide takes one of {', '.join(LEVELS)}, not {own['approvers_decide']}")
    if own.get("ci") and not re.match(r"(planned|declined)\b", own["ci"]):
        raise DepbookError(f"ci takes planned or declined, and why: ci='declined: ...', not {own['ci']}")
    for line in own.get("versions_in", []):
        parse_versions_in(line)
    for setting in ("gradle_runtime", "gradle_build", "gradle_gaps"):
        for name in own.get(setting, []):
            if re.search(r"[,\s]", name):  # it would match nothing
                raise DepbookError(f"{setting} takes one name each time: {setting}=a {setting}=b, not {name}")
    for name in own.get("gradle_gaps", []):
        is_shipped = name.endswith("untimeClasspath") and not re.match(TEST_CONFIGURATION, name)
        if is_shipped or name in own.get("gradle_runtime", []):
            raise DepbookError(f"gradle_gaps can't take {name}: what it holds gets into the product")
    for problem in filter(None, map(pattern_problem, own.get("private", []))):  # it would match nothing, and send names
        raise DepbookError(f"The setting private: {problem}")
    return CONFIG | own | {"osv_ecosystems": CONFIG["osv_ecosystems"] | own.get("osv_ecosystems", {})}


def parse_versions_in(line: str) -> tuple[str, str, str]:
    """'maven:g:a | build.gradle | toolVersion = "(.+?)"' -> the package, the files, and the expression."""
    parts = [part.strip() for part in line.split("|", 2)]
    try:
        if len(parts) < 3 or parse_package(parts[0])[1] or re.compile(parts[2]).groups != 1:
            raise DepbookError("it needs three parts, and one group in the expression")
    except (DepbookError, re.error) as error:
        raise DepbookError(f"versions_in: {line}: {error}. Write package | file | expression (version)") from error
    return parts[0], parts[1], parts[2]


def home() -> Path:
    return Path(os.environ.get("DEPBOOK_HOME") or Path.home() / ".depbook")


def repos_file() -> Path:
    return home() / "repos.toml" if home().is_dir() else home()


def load_repos() -> dict[str, Path]:
    """{name: folder} of the projects this machine watches."""
    path = repos_file()
    repos = load_toml(path).get("repos", {}) if path.exists() else {}
    return {name: Path(folder) for name, folder in repos.items()}


def save_repos(repos: dict[str, Path]) -> None:
    write(repos_file(), dump_toml({"repos": {name: str(folder) for name, folder in repos.items()}}))


def shared_groups() -> list[str]:
    """The groups that keep shared facts in the home folder."""
    return sorted(path.parent.name for path in home().glob("*/book")) if home().is_dir() else []


def group_of(config: Table) -> str:
    if not config["group"]:
        raise DepbookError("Which group is this project in? Say it once: config group=work, or personal")
    return config["group"]


def shared_book(config: Table) -> Path | None:
    """The home folder's facts of the project's group, or None."""
    return home() / config["group"] / "book" if config["group"] in shared_groups() else None


def sources(project: Path | None, config: Table) -> list[tuple[str, Path]]:
    """[(name, book folder)] this project may take facts from: its group's, and those other groups made public."""
    found = [(f"shared {group}", home() / group) for group in shared_groups()]
    found = [
        (name, folder / "book")
        for name, folder in found
        if folder.name == config["group"] or load_config(folder)["public"]
    ]
    for name, folder in load_repos().items():
        theirs = folder / ".depbook"
        if not theirs.is_dir() or (project and theirs.resolve() == project.resolve()):
            continue
        settings = load_config(theirs)
        if settings["public"] or (config["group"] and settings["group"] == config["group"]):
            found.append((name, theirs / "book"))
    # The group's shared facts first
    return sorted(found, key=lambda source: source[1] != shared_book(config))


Books = list[tuple[str, Path]]


def find_facts(
    project: Path | None, config: Table, key: str, others: Books | None = None
) -> tuple[str, Path] | tuple[None, None]:
    """Where the package's facts are: (whose, path), the project's own first; (None, None) when nowhere.
    others: the sources, for who asks about many packages."""
    own = [("this project", project / "book")] if project else []
    for name, folder in own + (sources(project, config) if others is None else others):
        if entry(folder, key).exists():
            return name, entry(folder, key)
    return None, None


def facts_of(project: Path | None, config: Table, key: str, others: Books | None = None) -> Table:
    path = find_facts(project, config, key, others)[1]
    return header(path) if path else {}


# --- Decisions: which one speaks for a package, and where it holds


def facts_for(
    project: Path | None, config: Table, decisions: dict[str, Table], key: str, others: Books | None = None
) -> Table:
    """The package's own facts, else those of the entry that covers it."""
    return facts_of(project, config, key, others) or facts_of(project, config, decided_in(decisions, key), others)


def asked_as(key: str, facts: Table) -> str:
    """The package to ask the registries and the advisory sources about."""
    return parse_package(facts["package"])[0] if facts.get("package") else key


def load_decisions(project: Path) -> dict[str, Table]:
    return {key: header(entry(project / "decisions", key)) for key in keys(project / "decisions")}


# Everybody with an account there gets names below them
SHARED_GROUPS = r"(io|com|org)\.(github|gitlab|bitbucket|gitee|sourceforge)\."


def pattern_problem(pattern: str) -> str:
    """A wildcard may stand only where one publisher owns all the names: anybody can publish npm's lit-something."""
    ecosystem, _, name = pattern.partition(":")
    owned = {
        "maven": rf"(?!{SHARED_GROUPS}\*)([\w-]+(\.[\w-]+)*|[\w-]+(\.[\w-]+)+\.\*):[\w.*-]+",  # com.* would be half of Maven
        "npm": r"@[\w.-]+/[\w.*-]+",
        "github": r"[\w.-]+/[\w.*-]+",
        "docker": r"([\w-]+|[\w.-]+/[\w.-]+)(/[\w.-]+)*/[\w.*-]+",  # ghcr.io/* would be all of that registry
    }
    try:
        parse_package(pattern.replace("*", "x"))
    except DepbookError as error:
        return str(error)
    if "@" in name[1:]:
        return f"{pattern}: leave the version out"
    if "*" in name and not re.fullmatch(owned.get(ecosystem, r"(?!)"), name):
        return f"{pattern}: a * needs an owner before it, as in maven:io.netty:* or npm:@lit/*"
    return ""


def decided_in(decisions: dict[str, Table], key: str) -> str:
    """The entry that decides on the package: its own, else the one that covers it most closely, else its own again."""
    if key in decisions:
        return key
    matching = [
        (len(pattern), other)
        for other, decision in decisions.items()
        for pattern in decision.get("covers", [])
        if not pattern_problem(pattern) and fnmatch.fnmatchcase(key, pattern_key(pattern))
    ]
    return max(matching)[1] if matching else key


def is_private(key: str, config: Table) -> bool:
    """Whatever the case: GitHub doesn't mind it, and a name sent by mistake can't be taken back."""
    return any(fnmatch.fnmatchcase(key.lower(), pattern_key(pattern).lower()) for pattern in config["private"])


def pattern_key(pattern: str) -> str:
    """'maven:io.netty:*' -> 'maven/io.netty/*'"""
    return parse_package(pattern.replace("*", "__any__"))[0].replace("__any__", "*")


def is_in(place: str, folders: Iterable[str]) -> bool:
    return any(place == folder or place.startswith(f"{folder}/") for folder in folders)


def parse_places(texts: Iterable[str]) -> list[str]:
    """Folders or files, written as from the project's root."""
    root = find_project().parent
    places = [text.replace("\\", "/").removeprefix("./").strip("/") for text in texts]
    for text, place in zip(texts, places, strict=True):
        if not place or not (root / place).resolve().is_relative_to(root.resolve()) or not (root / place).exists():
            raise DepbookError(f"Not a file or folder of this project: {text}. Write it as from {root}")
    return places


# --- Versions


def number(version: str) -> tuple[tuple[int, ...], bool] | None:
    """'4.1.137.Final' -> ((4, 1, 137), False); True for a suffix whose order we'd have to guess, such as -rc1.

    None when it isn't a version: a commit, a word, 4.1.x.
    """
    if len(version) > 100:  # nobody's version, and int() refuses thousands of digits
        return None
    match = re.fullmatch(
        r"v?(\d+(?:\.\d+)*)(?:\.(?:Final|RELEASE|GA)"
        r"|([-+]\w[\w.+-]*|\.(?!x\b)[A-Za-z][\w.+-]*|(?:a|b|rc)\d+))?",
        version.strip(),
    )
    if not match:
        return None
    parts = [int(part) for part in match[1].split(".")]
    while parts and parts[-1] == 0:
        parts.pop()
    return tuple(parts), bool(match[2])


def build_tag(version: str) -> tuple[str, int] | None:
    """'b7824' -> ('b', 7824), a tag that only counts builds. At most 5 digits: b782412 could be a short commit."""
    match = re.fullmatch(r"([A-Za-z]+)(\d{1,5})", version.strip())
    return (match[1], int(match[2])) if match else None


def bounds(spec: str) -> list[tuple[str, str]] | None:
    """A range as [(operator, version)], all of which must hold; None when it can't be read."""
    spec = spec.strip()
    maven = re.fullmatch(r"([\[(])([^,]*),([^,]*)([\])])", spec)
    if maven:
        opening, low, high, closing = maven.groups()
        found = [(">=" if opening == "[" else ">", low)] if low.strip() else []
        return found + ([("<=" if closing == "]" else "<", high)] if high.strip() else [])
    if re.fullmatch(r"[~^]\d+(\.\d+)*", spec):  # npm
        parts = [int(part) for part in spec[1:].split(".")]
        if spec[0] == "~":
            fixed = min(len(parts), 2)
        else:  # ^ fixes everything up to the first number that isn't 0
            fixed = next((i for i, part in enumerate(parts) if part), len(parts) - 1) + 1
        return [(">=", spec[1:]), ("<", ".".join(map(str, (*parts[: fixed - 1], parts[fixed - 1] + 1))))]
    if re.match(r"[<>=!]", spec):  # pip, and GitHub's advisories, some with a space for the comma: >=2.7.0 <=2.9.16
        spec = re.sub(r"(?<=\w)\s+(?=[<>=!])", ",", spec)
        clauses = [re.fullmatch(r"\s*(>=|<=|==|!=|>|<|=)\s*([^\s<>=!~]+)\s*", clause) for clause in spec.split(",")]
        return [(clause[1], clause[2]) for clause in clauses if clause] if all(clauses) else None
    return [("==", spec)] if spec else None


def holds(version: str, operator: str, bound: str) -> bool | None:
    """True, False, or None when we can't tell."""
    ours, theirs = number(version), number(bound)
    tag, other = build_tag(version), build_tag(bound)
    if tag and other and tag[0] == other[0] and not (ours or theirs):  # v8 is a version, not a tag
        ours, theirs = ((tag[1],), False), ((other[1],), False)
    if ours is None or theirs is None:
        return None
    if ours[0] == theirs[0] and (ours[1] or theirs[1]) and version != bound:
        return None  # 1.5.0-rc1 against 1.5.0
    difference = (ours[0] > theirs[0]) - (ours[0] < theirs[0])
    return {
        ">=": difference >= 0,
        "<=": difference <= 0,
        ">": difference > 0,
        "<": difference < 0,
        "!=": difference != 0,
    }.get(operator, difference == 0)


def in_range(version: str, spec: str) -> bool | None:
    """True, False, or None when we can't tell."""
    if version == spec:  # also a commit, a digest or a tag
        return True
    found = bounds(spec)
    if not found:
        return None
    return together([holds(version, operator, bound) for operator, bound in found], all_of=True)


def fixes_in(patched: str) -> list[str]:
    """'>= 1.5.2, 2.0.1' -> ['1.5.2', '2.0.1']; others write 1.5.2; 2.0.1 or ^1.5.2 || ^2.0.1"""
    fixes = [fix.strip(" >=^~") for fix in re.split(r"[,;]|\|\||(?<=\d)\s+(?=v?\d)", patched)]
    return [fix for fix in fixes if fix]


def from_start(found: re.Match[str]) -> str:
    """'7.0.0 < 7.28.0' -> '>=7.0.0 <7.28.0'"""
    before, start, operator, end = found.groups()
    return f"{before} >={start} {operator}{end}" if holds(start, "<", end) else found[0]


def alternatives(spec: str) -> list[str]:
    """An advisory's range as ranges that bounds can read, one of which must hold. People write them by hand:
    "7.0.0 < 7.28.0; 8.0.0 < 8.5.0", "2.19.0 - 2.21.0", "< 5.2.9, >= 6.0.0 < 6.2.8". What can't be read stays as it is.

    Not for approvals: there "<1, >=2" is a mistake, and must not approve nearly everything.
    """
    spec = spec.replace("\u2264", "<=").replace("\u2265", ">=").replace("=<", "<=")
    spec = re.sub(r"(?<=[\w.])\s+and\s+(?=[<>=])", ", ", spec)
    spec = re.sub(r"(?<![\w.-])v?(\d[\w.-]*)\s+-\s+v?(\d[\w.-]*)", r">=\1 <=\2", spec)
    # Without spaces only between two versions with a dot: 7.1-7.4.3, but not 8.0.0-alpha.3
    dotted = r"\d+(?:\.\d+)+"
    spec = re.sub(rf"(?<![\w.-])({dotted}(?:\.?[A-Za-z]\w*)?)-({dotted})(?![\w.-])", r">=\1 <=\2", spec)
    # A version before < is where the range starts, unless it isn't below the end
    spec = re.sub(r"(^|[,;|])\s*v?(\d[\w.-]*)\s*(<=?)\s*v?(\d[\w.-]*)", from_start, spec)
    found = []
    for part in map(str.strip, re.split(r"\|\||;", spec)):
        maven = r"[\[(][^,\[\]()]*,[^,\[\]()]*[\])]"
        if re.fullmatch(rf"{maven}(\s*,\s*{maven})*", part):
            found += re.findall(maven, part)
            continue
        clauses = [clause for clause in re.split(r"\s*,\s*|(?<=\w)\s*(?=[<>=])", part) if clause]
        is_mixed = re.match(r"[^<>=,]+\s[<>=]", part)  # "7.5 < 7.1" may mean anything
        if is_mixed or not all(bounds(clause) for clause in clauses):
            found.append(part)
            continue
        ranges, ends = [[]], {}  # ends: the direction, < or > -> the bound the last range has there
        for clause in clauses:
            operator, bound = (bounds(clause) or [("", "")])[0]
            # A range has one bound in each direction, and nothing is below 5.2.9 and above 6.0.0. = 1.5 is one by itself
            is_past = operator[0] == ">" and "<" in ends and holds(bound, ">=", ends["<"])
            if ranges[-1] and (operator[0] == "=" or "=" in ends or operator[0] in ends or is_past):
                ranges.append([])
                ends = {}
            ranges[-1].append(clause)
            ends[operator[0]] = bound
        found += [",".join(each) for each in ranges]
    return found


def begins_alike(one: str, other: str, length: int) -> bool:
    """Whether both are of one line: 4.1.142 and 4.1.136 for the length 2."""
    first, second = number(one), number(other)
    return bool(first and second) and (*first[0], 0)[:length] == (*second[0], 0)[:length]


def after_own_fix(version: str, spec: str, patched: str, elsewhere: str, answer: bool | None) -> bool | None:
    """The answer for a version inside a range, unless it has the fix made for its own line, 4.1 of 4.1.142: projects
    write "<= 4.2.15, fixed in 4.2.16" and mean 4.2 only."""
    ours, found = number(version), bounds(spec) or []
    if not ours or ours[1] or not fixes_in(patched):
        return answer
    lows = [bound for operator, bound in found if operator.startswith(">")]

    def reached(length: int, fixes: list[str]) -> bool:
        """Whether it has all the fixes that begin like it. One below the range's start was for something else."""
        own = [fix for fix in fixes if begins_alike(fix, version, length) and all(holds(fix, ">", low) for low in lows)]
        return bool(own) and all(holds(version, ">=", fix) for fix in own)

    if reached(2, fixes_in(elsewhere) or fixes_in(patched)):
        # "<= 1.5, fixed in 1.5" contradicts itself
        is_last = any(operator in ("<=", "=", "==") and holds(version, "==", bound) for operator, bound in found)
        return None if is_last else False
    # 2.9 may have what was fixed in 2.5.1 and 3.0, or not
    return None if len(fixes_in(patched)) > 1 and spec.strip() and reached(1, fixes_in(patched)) else answer


def is_affected(version: str, spec: str, patched: str, elsewhere: str = "") -> bool | None:
    """What an advisory's range and its fixes, "1.5.2, 2.0.1", say together. None when we can't tell.

    elsewhere: the fixes in all lines of the advisory, for a line that names none.
    """
    answers = []
    for each in alternatives(spec):
        answer = is_affected_in(version, each, patched, elsewhere)
        answers.append(answer if answer is False else after_own_fix(version, each, patched, elsewhere, answer))
    return together(answers, all_of=False)


def is_affected_in(version: str, spec: str, patched: str, elsewhere: str) -> bool | None:
    found = bounds(spec) or []
    fixes = fixes_in(patched)
    reached = {holds(version, ">=", fix) for fix in fixes}
    known = {holds(version, ">=", fix) for fix in fixes if number(fix) or build_tag(fix)}  # not "none yet", or a commit
    inside = in_range(version, spec)
    is_read = all(number(bound) or build_tag(bound) for _, bound in found)
    if is_read and any(operator in ("<", "<=", "=", "==") for operator, _ in found):
        # A bare 15.0.0 is an end too: people write it for all of 15
        ends = [(operator, bound) for operator, bound in found if operator in ("<", "<=", "==")]
        passed = [end for end in ends if holds(version, "<" if end[0] == "<" else "<=", end[1]) is False]
        next_fix = [fix for fix in fixes if begins_alike(fix, version, 2) and holds(version, ">=", fix) is False]
        if passed and (known == {False} or next_fix):  # past its end but below the fix: one of them is wrong
            return None
        if passed and not known and not any(is_fixed_after(version, *end, fixes_in(elsewhere)) for end in passed):
            return None
        return inside
    if reached == {True}:  # the range has no end, so the fix is the end
        return False
    return True if not spec.strip() and reached == {False} else inside


def is_fixed_after(version: str, operator: str, end: str, fixes: list[str]) -> bool:
    """Whether a range without a fix really ends there. "<= 1.5" may only be the last version somebody tried."""
    return operator == "<" or any(holds(fix, ">", end) and holds(version, ">=", fix) for fix in fixes)


def together(answers: Iterable[bool | None], all_of: bool) -> bool | None:
    """all() or any() where None is "can't tell"."""
    decisive = not all_of
    if decisive in answers:
        return decisive
    return None if None in answers else all_of


# --- Advisories. Sources lag, contradict each other and go out of date, so each one's answer is kept and shown


def osv_reports(url: str, ecosystem: str, name: str, version: str | None) -> list[Table]:
    """What one OSV database lists for this version, or for the package when there is none."""
    query = {"package": {"ecosystem": ecosystem, "name": name}} | ({"version": version} if version else {})
    reports = []
    for advisory in osv_query(url, query):
        ranges = [
            versions
            for affected in advisory.get("affected", [])
            if affected.get("package", {}).get("name", "").lower() == name.lower()
            for versions in affected.get("ranges", [])
            if versions.get("type") != "GIT"
        ]
        reports.append(osv_report(advisory, ranges))
    return reports


def osv_commit_reports(url: str, repository: str, commit: str) -> list[Table]:
    """What one OSV database lists for a commit. Its fixes are commits too."""
    address = f"https://github.com/{repository}".lower()
    reports = []
    for advisory in osv_query(url, {"commit": commit}):
        ranges = [
            versions
            for affected in advisory.get("affected", [])
            for versions in affected.get("ranges", [])
            if versions.get("type") == "GIT" and versions.get("repo", "").lower().removesuffix(".git") == address
        ]
        reports.append(osv_report(advisory, ranges))
    return reports


# --- GitHub's reviewed copy of an advisory, which OSV has. It settles what a project wrote unclearly


def reviews_of(group: list[tuple[str, Table]], key: str, version: str, config: Table) -> tuple[list[str], list[str]]:
    """What clears this version of an advisory that only the project's own feed has, and notes on what went wrong.

    Nothing clears it when the project says clearly that it is affected: the review may be older, or wrong.
    """
    ecosystem = config["osv_ecosystems"].get(key.split("/")[0])
    written = [line for _, each in group for line in each.get("written", [])]
    if not ecosystem or not all(each.get("written") for _, each in group) or is_surely_affected(version, written):
        return [], []
    cleared, notes = [], []
    for identifier in sorted({name for _, each in group for name in each["names"] if name.startswith("GHSA-")}):
        for url in config["osv_urls"]:
            source = urllib.parse.urlsplit(url).netloc
            try:
                advisory = fetch(f"{url.rstrip('/')}/v1/vulns/{identifier}")[0]
                ranges = reviewed_ranges(advisory, key, ecosystem, version)
            except ODD as error:
                if not is_missing(error):
                    notes.append(f"{source}: no reviewed copy of {identifier} read ({error})")
                continue
            if not is_outside(version, ranges) or not is_known_to(ranges, version, written):
                return [], notes
            said = " || ".join(f">= {low}, < {fixed}" for low, fixed in ranges)
            cleared.append(f"{source}: {identifier} NOT affected, GitHub's review says {said}")
    return cleared, notes


def reviewed_ranges(advisory: Table, key: str, ecosystem: str, version: str) -> list[tuple[str, str]]:
    """The affected ranges as (first, fixed). None at all when one has no fix, or the advisory wasn't reviewed."""
    if advisory.get("withdrawn") or (advisory.get("database_specific") or {}).get("github_reviewed") is not True:
        return []
    ours, name = key.split("/")[0], feed_name(key.split("/")[0], name_of(key))
    found = []
    for affected in advisory.get("affected", []):
        package = affected.get("package") or {}
        if package.get("ecosystem") != ecosystem or feed_name(ours, package.get("name")) != name:
            continue
        ranges = [each for each in affected.get("ranges", []) if each.get("type") != "GIT"]
        if not ranges or version in affected.get("versions", []):
            return []
        for each in ranges:
            events = [next(iter(event.items())) for event in each.get("events", [])]
            starts, ends = events[::2], events[1::2]
            if [kind for kind, _ in starts] != ["introduced"] * len(ends) or {kind for kind, _ in ends} != {"fixed"}:
                return []  # last_affected may only be the last version somebody tried
            found += [(low, fixed) for (_, low), (_, fixed) in zip(starts, ends, strict=True)]
    return found


def is_outside(version: str, ranges: list[tuple[str, str]]) -> bool:
    """Whether it surely lies in none of the ranges, and has at least one of the fixes."""
    is_apart = all(holds(version, ">=", low) is False or holds(version, "<", fixed) is False for low, fixed in ranges)
    return is_apart and any(holds(version, ">=", fixed) for _, fixed in ranges)


def is_surely_affected(version: str, written: list[tuple[str, str]]) -> bool:
    """Whether the project's own ranges and fixes, (range, fix), leave no doubt that this version is affected."""
    for spec, patched in written:
        later = [fix for fix in fixes_in(patched) if holds(version, "<", fix) is not False and number(fix)]
        if any(begins_alike(fix, version, 2) for fix in later):
            return True
        for each in alternatives(spec):
            found = bounds(each) or []
            if not found or any(holds(version, operator, bound) is False for operator, bound in found):
                continue
            ends = [bound for operator, bound in found if operator in ("<", "<=", "=", "==") and number(bound)]
            has_start = any(operator in (">", ">=") for operator, _ in found)
            # Without a start, as in "<= 4.2.7", it may be meant for 4.2 only
            if any(begins_alike(end, version, 2) for end in ends) or (has_start and (ends or later)):
                return True
    return False


def is_known_to(ranges: list[tuple[str, str]], version: str, written: list[tuple[str, str]]) -> bool:
    """Whether the review has every version from ours on that the project names. Else the project knows of more."""
    named = {each for line in written for text in line for each in re.findall(r"(?<![\w.])v?(\d+(?:\.\w+)*)", text)}
    return all(
        any(holds(each, ">=", low) and holds(each, "<=", fixed) for low, fixed in ranges)
        for each in named
        if holds(each, ">=", version) is not False
    )


ACTIONS = "GitHub Actions"  # OSV's name for that ecosystem


def action_reports(url: str, repository: str, version: str) -> list[Table]:
    """What one OSV database lists for a GitHub action, compared here: asked with a version, OSV answers nothing at all."""
    stated = fetch_if_changed(f"{GITHUB_API}repos/{repository}")[0].get("full_name") or repository
    reports = {}
    for name in sorted({repository, stated, stated.lower()}):  # OSV minds the case, and doesn't know of a new name
        for advisory in osv_query(url, {"package": {"ecosystem": ACTIONS, "name": name}}):
            lines = [
                line
                for affected in advisory.get("affected", [])
                if (affected.get("package") or {}).get("ecosystem") == ACTIONS and affected["package"]["name"] == name
                for line in action_ranges(affected)
            ]
            if not lines:
                continue
            elsewhere = ",".join(patched for _, patched in lines)
            verdicts = [is_tag_affected(version, spec, patched, elsewhere) for spec, patched in lines]
            reports[advisory["id"]] = osv_report(advisory, affected_ranges(advisory, name)) | {
                "affected": together(verdicts, all_of=False)
            }
    return list(reports.values())


def affected_ranges(advisory: Table, name: str) -> list[Table]:
    return [
        versions
        for affected in advisory.get("affected", [])
        if affected.get("package", {}).get("name") == name
        for versions in affected.get("ranges", [])
        if versions.get("type") != "GIT"
    ]


def action_ranges(affected: Table) -> list[tuple[str, str]]:
    """OSV's events as (range, fix), the way a project's own feed writes them."""
    # Where nothing was fixed, the end of the range is only here
    known = (affected.get("database_specific") or {}).get("last_known_affected_version_range", "")
    found = []
    for versions in affected.get("ranges", []):
        if versions.get("type") == "GIT":
            continue
        low = None
        for event in versions.get("events", []):
            if "introduced" in event:
                low = event["introduced"]
            elif "fixed" in event:
                found.append((f">= {low or 0}, < {event['fixed']}", event["fixed"]))
                low = None
            elif "last_affected" in event:
                found.append((f">= {low or 0}, <= {event['last_affected']}", ""))
                low = None
        if low is not None:
            found.append((", ".join(filter(None, (f">= {low}", known))), ""))
    return found or [(" || ".join(affected.get("versions", [])), "")]


def is_tag_affected(version: str, spec: str, patched: str, elsewhere: str) -> bool | None:
    """v4 and v4.1 are tags that move, so they are judged by the first and the last version they may stand for."""
    if version == spec or not re.fullmatch(r"v?\d+(\.\d+)?", version):
        return is_affected(version, spec, patched, elsewhere)
    first, last = (version + part * (2 - version.count(".")) for part in (".0", ".99999"))
    ends = {is_affected(each, spec, patched, elsewhere) for each in (first, last)}
    between = any(
        holds(bound, ">", first) and holds(bound, "<=", last)
        for each in alternatives(spec)
        for _, bound in bounds(each) or []
    )
    return ends.pop() if len(ends) == 1 and not (between and False in ends) else None


def is_action(repository: str, commit: str) -> bool:
    for name in ("action.yml", "action.yaml"):
        try:
            fetch(f"https://raw.githubusercontent.com/{repository}/{commit}/{name}", head=True)
            return True
        except OSError as error:
            if not is_missing(error):
                raise
    return False


def osv_query(url: str, query: Table) -> list[Table]:
    found = []
    while True:
        answer, _ = fetch(f"{url.rstrip('/')}/v1/query", query)
        found += answer.get("vulns", [])
        if not answer.get("next_page_token"):
            break
        query = query | {"page_token": answer["next_page_token"]}
    return [advisory for advisory in found if not advisory.get("withdrawn")]


def osv_report(advisory: Table, ranges: list[Table]) -> Table:
    return report(
        advisory["id"],
        advisory.get("aliases"),
        True,
        {event["fixed"] for versions in ranges for event in versions.get("events", []) if "fixed" in event},
        advisory.get("summary"),
        (advisory.get("database_specific") or {}).get("severity"),
        advisory.get("modified"),
    ) | {"published": advisory.get("published")}


@functools.cache  # several advisories ask about the same version
def commit_of(repository: str, version: str) -> str:
    """The commit itself, or the one its tag points to: 1.9.6 may be tagged v1.9.6."""
    if re.fullmatch(r"[0-9a-f]{40}", version):
        return version
    problem = ""
    for tag in (version, f"v{version}") if version[0].isdigit() else (version,):
        try:
            return fetch(f"{GITHUB_API}repos/{repository}/commits/refs/tags/{urllib.parse.quote(tag)}")[0]["sha"]
        except (OSError, ValueError) as error:
            problem = str(error)
    raise OSError(f"no commit found for {version}: {problem}. Ask with the commit as the version")


def has_fix(repository: str, version: str, patched: str) -> tuple[bool | None, str]:
    """Whether the version's history holds every commit named as the fix, and what to say about it.

    Never False: a fix that isn't there may have been applied as another commit.
    """
    fixes = fixes_in(patched)
    if not fixes or not all(re.fullmatch(r"(?=.*[a-f])[0-9a-f]{7,40}", fix) for fix in fixes):  # 20250622 is a date
        return None, ""
    for fix in fixes:
        try:
            # The second page leaves out the changed files, which can be megabytes
            url = f"{GITHUB_API}repos/{repository}/compare/{fix}...{commit_of(repository, version)}?per_page=1&page=2"
            status = fetch(url)[0].get("status")
        except (OSError, ValueError) as error:
            return None, f"nobody said whether {version} has {fix} ({error})"
        if status not in ("ahead", "identical"):
            return None, f"{fix} is not in the history of {version}"
    return True, f"its fix {', '.join(fixes)} is in the history of {version}"


def feed_name(ecosystem: str, name: str | None) -> str:
    """A package's name as people write it by hand, made comparable: Products.CMFPlone is products-cmfplone on PyPI."""
    name = (name or "").strip().lower()
    return re.sub(r"[-_.]+", "-", name) if ecosystem == "pypi" else name


def feed_reports(
    repository: str, key: str, version: str, advisories: list[Table] | None = None
) -> tuple[list[Table], set[str]]:
    """What a project's own feed (its GitHub Security tab) says about this version, and which packages it names.
    advisories: an answer from before, when there is no new one."""
    ecosystem, name = key.split("/")[0], name_of(key)
    reports, named = [], set()
    # A github: package is the repository itself, and its advisories name it in many ways, or not at all
    whole = name.lower() == repository.lower()
    names = {feed_name(ecosystem, name), *(["", name.lower().split("/")[-1]] if whole else [])}
    for advisory in feed(repository) if advisories is None else advisories:
        packages = [(item.get("package") or {}, item) for item in advisory.get("vulnerabilities") or []]
        named |= {package.get("name") for package, _ in packages if package.get("name")}
        ours = [item for package, item in packages if feed_name(ecosystem, package.get("name")) in names]
        named |= {name} if ours else set()
        if whole:
            ours = ours or [item for _, item in packages] or [{}]  # {}: no version named, so nobody can tell
            named.add(name)
        if not ours or advisory.get("withdrawn_at"):
            continue
        ranges = [(item.get("vulnerable_version_range") or "", item.get("patched_versions") or "") for item in ours]
        verdicts, evidence, elsewhere = [], [], ",".join(patched for _, patched in ranges)
        for spec, patched in ranges:
            verdict = (is_tag_affected if whole else is_affected)(version, spec, patched, elsewhere)
            if verdict is None and whole:  # only then does the version surely name a commit of this repository
                fixed, why = has_fix(repository, version, patched)
                verdict = False if fixed else None
                evidence += [why] if why else []
            verdicts.append(verdict)
        fixes = {item["patched_versions"] for item in ours if item.get("patched_versions")}
        reports.append(
            report(
                advisory["ghsa_id"],
                [advisory.get("cve_id")],
                together(verdicts, all_of=False),
                fixes,
                advisory.get("summary"),
                advisory.get("severity"),
                advisory.get("updated_at"),
            )
            | {"evidence": "; ".join(evidence), "published": advisory.get("published_at"), "written": ranges}
        )
    return reports, named


def report(
    identifier: str,
    aliases: list[str | None] | None,
    affected: bool | None,
    fixes: set[str],
    summary: str | None,
    severity: str | None,
    changed: str | None,
) -> Table:
    severity = (severity or "severity unknown").lower().replace("moderate", "medium")
    in_order = sorted(fixes, key=lambda fix: (number(fix) or ((),))[0])
    fixed = f"fixed in {', '.join(in_order)}" if fixes else "no fix named"
    return {
        "id": identifier,
        "names": {identifier, *filter(None, aliases or [])},
        "affected": affected,
        "summary": summary,
        "severity": severity,
        "fixes": fixes,
        "details": f"{severity}, {fixed}, changed {(changed or 'at an unknown time')[:10]}",
    }


def feed_address(repository: str) -> str:
    return f"{GITHUB_API}repos/{repository}/security-advisories?per_page=100"


@functools.cache  # one repository serves many packages
def feed(repository: str) -> list[Table]:
    url = feed_address(repository)
    found = []
    while url:
        page, headers = fetch_if_changed(url)
        found += page
        url = next_page(headers.get("Link"))
    return found


def next_page(link: str | None) -> str | None:
    following = re.search(r'<([^>]+)>; rel="next"', link or "")
    return following[1] if following else None


def kept_feed(repository: str) -> tuple[list[Table], datetime.date] | None:
    """What a feed said the last time, whole, and when. It doesn't know what is new, so it never makes a version clean."""
    url, found, times = feed_address(repository), [], []
    while url:
        kept = recall(url)
        if not kept:
            return None
        found += kept["answer"]
        times.append(kept["asked"])
        url = next_page(kept["link"])
    return found, datetime.date.fromtimestamp(min(times))


def kept_file(name: str) -> Path:
    """Where an answer is kept on this machine, for all projects. Deleting the folder only costs time."""
    home_folder = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    folder = Path(os.environ.get("DEPBOOK_CACHE") or Path(home_folder) / "depbook")
    return folder / f"{hashlib.sha256(name.encode()).hexdigest()}.json"


def recall(name: str) -> Table:
    try:
        kept = json.loads(kept_file(name).read_text(encoding="utf-8"))
        return kept if kept["name"] == name else {}
    except (OSError, ValueError, LookupError, TypeError):  # none, or cut short: then it is asked again
        return {}


def remember(name: str, answer: Table) -> None:
    file = kept_file(name)
    part = file.with_suffix(f".{os.getpid()}-{threading.get_ident()}")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        part.write_text(json.dumps(answer | {"name": name}), encoding="utf-8")
        part.replace(file)  # whole or not at all
    except OSError:  # a full disk, or another depbook reads it right now
        part.unlink(missing_ok=True)


def from_environment(name: str, default: int, least: int, most: int) -> int:
    """What depends on the machine, not on the project."""
    text = os.environ.get(name) or str(default)
    if not text.isdecimal() or not least <= int(text) <= most:
        raise DepbookError(f"{name} takes a number from {least} to {most}, not {text}")
    return int(text)


def pool_of_threads() -> concurrent.futures.ThreadPoolExecutor:
    """For questions to the sources. GitHub refuses more than 100 at a time."""
    return concurrent.futures.ThreadPoolExecutor(from_environment("DEPBOOK_PARALLEL", 16, 1, 64))


def fetch_if_changed(url: str) -> tuple[typing.Any, typing.Any]:
    """The answer, at most DEPBOOK_CACHE_MINUTES old. After that it is asked again, and when nothing changed GitHub says
    so and doesn't count the call."""
    # A new advisory waits longer than an hour for somebody to run depbook
    minutes = from_environment("DEPBOOK_CACHE_MINUTES", 60, 0, 1440)
    kept = recall(url)
    if kept and 0 <= time.time() - kept.get("asked", 0) < minutes * 60:  # below 0: some clock was wrong
        return kept["answer"], {"Link": kept["link"]}
    try:
        answer, headers = fetch(url, etag=kept.get("etag", ""))
    except urllib.error.HTTPError as error:
        if error.code != 304 or not kept:
            raise
        remember(url, kept | {"asked": time.time()})
        return kept["answer"], {"Link": kept["link"]}
    if headers.get("ETag"):
        kept = {"etag": headers["ETag"], "link": headers.get("Link"), "answer": answer, "asked": time.time()}
        remember(url, kept)
    return answer, headers


# What GitHub last said about its limit. Its /rate_limit can't be trusted: on 2026-12-30 it said 4988 calls were left,
# and every other answer said 0
GITHUB: Table = {"left": None, "until": 0.0}


def note_limit(headers: typing.Any) -> None:
    if (headers.get("x-ratelimit-remaining") or "").isdecimal():
        GITHUB["left"] = int(headers["x-ratelimit-remaining"])
        GITHUB["until"] = float(headers.get("x-ratelimit-reset") or 0)


def limit_ends() -> str:
    return datetime.datetime.fromtimestamp(GITHUB["until"]).strftime("%H:%M")


def fetch(
    url: str, body: Table | None = None, head: bool = False, text: bool = False, etag: str = "", raw: bool = False
) -> tuple[typing.Any, typing.Any]:
    """The JSON answer, or its text, or its bytes for raw, or None for head, and the headers. Only GitHub gets the token: without it, 60 calls an hour."""
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/vnd.pypi.simple.v1+json, application/json",
        "User-Agent": "depbook",  # GitHub refuses a request without one
    }
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    is_github = url.startswith(GITHUB_API)
    if is_github and GITHUB["left"] == 0 and time.time() < GITHUB["until"]:  # more calls would only prolong it
        raise LimitError(f"GitHub allows no more calls until {limit_ends()}")
    if token and is_github:
        headers["Authorization"] = f"Bearer {token}"
    if etag:
        headers["If-None-Match"] = etag
    data = json.dumps(body).encode() if body else None
    try:
        content, answered = ask(url, data, headers, "HEAD" if head else "POST" if data else "GET")
    except urllib.error.HTTPError as error:
        if is_github:
            note_limit(error.headers)
        raise
    except http.client.HTTPException as error:  # such as an answer cut short
        raise OSError(f"{type(error).__name__}: {error}") from error
    if is_github:
        note_limit(answered)
    if raw:
        return content, answered
    return None if head else content.decode(errors="replace") if text else json.loads(content), answered


KEPT = threading.local()  # each thread's open connections, by host


@functools.cache
def tls() -> ssl.SSLContext | None:
    """For all connections, since reading the certificates takes 0.1 s. None behind a proxy, which only urllib handles."""
    return None if urllib.request.getproxies() else ssl.create_default_context()


def ask(url: str, data: bytes | None, headers: dict[str, str], method: str) -> tuple[bytes, http.client.HTTPMessage]:
    """The answer and its headers. Keeps the connection open, as opening one takes longer than most answers. A proxy, a
    redirect, or a connection that was closed meanwhile is left to urllib."""
    address = urllib.parse.urlsplit(url)
    if address.scheme == "https" and tls():
        kept = vars(KEPT)
        connection = kept.get(address.netloc) or http.client.HTTPSConnection(address.netloc, timeout=30, context=tls())
        try:
            path = urllib.parse.urlunsplit(("", "", address.path or "/", address.query, ""))
            connection.request(method, path, data, headers)
            response = connection.getresponse()
            content = response.read()
        except (OSError, http.client.HTTPException) as error:
            kept.pop(address.netloc, None)
            connection.close()
            if isinstance(error, TimeoutError):  # urllib would wait as long again
                raise
        else:
            kept[address.netloc] = connection
            if response.status == 304 or response.status >= 400:
                body = io.BytesIO(content)
                raise urllib.error.HTTPError(url, response.status, response.reason, response.headers, body)
            if response.status < 300:
                return content, response.headers
    request = urllib.request.Request(url, data, headers, method=method)
    with urllib.request.build_opener(SameHost).open(request, timeout=30) as response:
        return response.read(), response.headers


class SameHost(urllib.request.HTTPRedirectHandler):
    """Follows a redirect, but takes the token to no other host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001, ANN201
        following = super().redirect_request(req, fp, code, msg, headers, newurl)
        # Not req.host: behind a proxy that is the proxy's
        before, after = (urllib.parse.urlsplit(url) for url in (req.full_url, newurl))
        if following and (before.scheme, before.netloc) != (after.scheme, after.netloc):
            following.remove_header("Authorization")
        return following


# What an answer that isn't as documented can raise. It is no answer then, and must not stop the others
ODD = (OSError, ValueError, LookupError, TypeError, AttributeError)


def is_missing(error: Exception) -> bool:
    return isinstance(error, urllib.error.HTTPError) and error.code in (404, 410)


def github_name(address: str | None) -> str:
    """owner/name out of any way to write a repository: https, git@, scm:git:, or npm's github:owner/name."""
    text = address.strip() if isinstance(address, str) else ""
    match = re.search(r"github\.com[/:]([\w.-]+/[\w.-]+)", text) or re.fullmatch(r"(?:github:)?([\w.-]+/[\w.-]+)", text)
    name = match[1].removesuffix(".git") if match else ""
    return "" if name.startswith("sponsors/") else name


def repository_of(key: str, version: str, config: Table) -> str:
    """The GitHub repository its registry names for a package, or nothing when it names none there."""
    ecosystem, name = key.split("/", 1)
    quoted = urllib.parse.quote(version, safe="")
    if ecosystem == "npm":
        stated = fetch(f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}/{quoted}")[0].get("repository")
        return github_name(stated.get("url") if isinstance(stated, dict) else stated)
    if ecosystem == "pypi":
        info = fetch(f"https://pypi.org/pypi/{name}/{quoted}/json")[0].get("info", {})
        links = {label.lower(): link for label, link in (info.get("project_urls") or {}).items()}
        # Other links may lead to a sponsor's or a documentation tool's repository
        wanted = [link for label, link in links.items() if re.search(r"source|repo|code|github", label)]
        wanted += [links.get("homepage"), info.get("home_page")]
        return next(filter(None, (github_name(link) for link in wanted if link and "github.com" in link)), "")
    if ecosystem == "maven":
        return pom_repository(name, version, tuple(config["maven_urls"]))
    return ""


def pom_repository(name: str, version: str, urls: tuple[str, ...]) -> str:
    """What the POM says, else its parent's, and so on. Eight at most, against a loop."""
    for _ in range(8):
        try:
            pom = xml.etree.ElementTree.fromstring(pom_text(name, version, urls))
        except xml.etree.ElementTree.ParseError:
            return ""
        for where in ("scm/{*}url", "scm/{*}connection", "scm/{*}developerConnection", "url"):
            found = pom.findtext("{*}" + where) or ""
            if "github.com" in found and github_name(found):
                return github_name(found)
        parent = [(pom.findtext("{*}parent/{*}" + part) or "").strip() for part in ("groupId", "artifactId", "version")]
        if not all(parent) or "$" in "".join(parent):
            return ""
        name, version = f"{parent[0]}/{parent[1]}", parent[2]
    return ""


@functools.cache  # many modules share a parent
def pom_text(name: str, version: str, urls: tuple[str, ...]) -> str:
    group, artifact = name.split("/")
    for path in (gradle_cache() / group / artifact / version).glob(f"*/{artifact}-{version}.pom"):
        return path.read_text(encoding="utf-8", errors="replace")
    problems: list[OSError] = []
    for url in urls:
        try:
            return fetch(f"{url.rstrip('/')}/{pom_path(name, version)}", text=True)[0]
        except OSError as error:
            problems.append(error)
    raise next((each for each in problems if not is_missing(each)), problems[0])


def gradle_cache() -> Path:
    """What Gradle has downloaded on this machine, for all projects: <group>/<artifact>/<version>/<hash>/<file>."""
    return Path(os.environ.get("GRADLE_USER_HOME") or Path.home() / ".gradle") / "caches/modules-2/files-2.1"


class Gap(typing.NamedTuple):
    """A question nobody answered."""

    source: str
    package: str  # npm:a@1.2, or nothing when it is about many
    reason: str  # for a script: http-404, timeout, limit, unreadable, no-answer or unknown-version
    text: str


class LimitError(OSError):
    """GitHub allows no more calls for now."""


def reason_of(error: Exception) -> str:
    if isinstance(error, urllib.error.HTTPError):
        return f"http-{error.code}"
    if isinstance(error, LimitError):
        return "limit"
    if isinstance(error, TimeoutError):
        return "timeout"
    return "no-answer" if isinstance(error, OSError) else "unreadable"


def written(key: str, version: str | None = "") -> str:
    """The way commands take it: npm:vite@7.3.8."""
    return f"{key.split('/')[0]}:{name_of(key)}{f'@{version}' if version else ''}"


def find_feeds(wanted: dict[str, str], config: Table, reserve: int) -> tuple[dict[str, str], set[str], list[Gap]]:
    """({key: repository}, unread keys, gaps) for {key: version}: whose repository is known and has answered. Hundreds of
    small questions, so several at a time. When GitHub's limit is too low for all, it reads what it can, and the next run
    goes on from there. reserve: the calls that others will need."""

    def look_up(each: Keyed) -> tuple[str, Gap | None]:
        name = f"repository of {'@'.join(each)}"  # what was published stays as it is
        kept = recall(name).get("repository")
        if kept:
            return kept, None
        try:
            repository = repository_of(*each, config)
            if repository:
                remember(name, {"repository": repository})
            return repository, None
        except ODD as error:  # a registry without it is a private package: no source, no failure
            text = f"{each[0]}: nobody said where its repository is ({error})"
            return "", None if is_missing(error) else Gap("registry", written(*each), reason_of(error), text)

    with pool_of_threads() as pool:
        answers = dict(zip(wanted, pool.map(look_up, wanted.items()), strict=True))
        notes = [problem for _, problem in answers.values() if problem]
        repositories = sorted({repository for repository, _ in answers.values() if repository})
        fresh = [repository for repository in repositories if not recall(feed_address(repository))]
        if fresh:
            try_feed(fresh[0])  # its answer says how many calls are left
        left, unread = GITHUB["left"], set()
        if left is not None and left - reserve < len(fresh) - 1 and time.time() < GITHUB["until"]:
            unread = set(fresh[1 + max(0, left - reserve) :])
            text = (
                f"{len(unread)} of {len(repositories)} projects' own feeds weren't read: GitHub's limit is used up until "
                f"{limit_ends()}. The others are kept, so run it again then"
                + ("" if os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") else ", or set GITHUB_TOKEN")
            )
            notes.append(Gap("api.github.com", "", "limit", text))
        asked = [repository for repository in repositories if repository not in unread]
        problems = dict(zip(asked, pool.map(try_feed, asked), strict=True))
    failed = {repository: error for repository, error in problems.items() if error and not is_missing(error)}
    if failed:
        names = f"{', '.join([*failed][:5])}{f' and {len(failed) - 5} more' if len(failed) > 5 else ''}"
        first = next(iter(failed.values()))
        notes.append(Gap("api.github.com", "", reason_of(first), f"no answer from the feeds of {names} ({first})"))
    read = {repository for repository, error in problems.items() if not error}
    read |= {repository for repository in failed if kept_feed(repository)}
    return (
        {key: repository for key, (repository, _) in answers.items() if repository in read},
        {key for key, (repository, _) in answers.items() if repository in unread or repository in failed},
        notes,
    )


def try_feed(repository: str) -> Exception | None:
    """Reads a feed for later. Returns its error, which comes again then."""
    try:
        feed(repository)
    except ODD as error:
        return error
    return None


def feeds_of(key: str, facts: Table) -> tuple[list[str], list[str]]:
    """The project's GitHub repositories to query, and the pages only a person can read."""
    links = [facts.get("repository", ""), *facts.get("feeds", [])]
    if key.startswith("github/"):  # an action is its repository
        links.insert(0, f"https://github.com/{key.split('/', 1)[1]}")
    repositories, pages = [], []
    for link in filter(None, links):
        match = re.match(r"https://github\.com/([\w.-]+/[\w.-]+)", link)
        if match:
            repositories.append(match[1].removesuffix(".git"))
        elif link != facts.get("repository"):
            pages.append(link)
    return list(dict.fromkeys(repositories)), pages


def why_unknown(key: str, version: str, config: Table) -> str:
    """Why we can't say that this version exists, or nothing when its registry has it."""
    ecosystem, name = key.split("/", 1)
    quoted = urllib.parse.quote(version, safe="")
    if ecosystem == "npm":
        urls = [f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}/{quoted}"]
    elif ecosystem == "pypi":
        urls = [f"https://pypi.org/pypi/{name}/{quoted}/json"]
    elif ecosystem == "maven":
        urls = [f"{url.rstrip('/')}/{pom_path(name, version)}" for url in config["maven_urls"]]
    else:
        return f"depbook knows no registry of {ecosystem}, so nobody checked that {version} exists"
    problems = []
    for url in urls:
        try:
            fetch(url, head=True)
        except OSError as error:
            problems.append(f"{urllib.parse.urlsplit(url).netloc}: {error}")
            continue
        return ""
    return f"no registry has {version}, or none answered ({'; '.join(problems)}). Check the name and the version"


class Answer(typing.NamedTuple):
    problems: set[str]  # of PROBLEMS
    lines: list[str]
    found: int  # how many advisories it lists
    failed: bool  # whether a source didn't answer
    open_lines: list[str]  # those of lines that need an answer
    data: Table  # the same for --json


def look_up_advisories(
    key: str,
    version: str,
    facts: Table,
    config: Table,
    decision: Table,
    exists: bool = False,
    places: Collection[str] = (),
    since: datetime.date | None = None,
    pins: Iterable[str] = (),
) -> Answer:
    """What every source says, also about the package's new name when it was renamed."""
    first = look_up_name(key, version, facts, config, decision, exists, places, since, pins)
    if not facts.get("renamed_to"):
        return first
    new = parse_package(facts["renamed_to"])[0]
    if is_private(new, config):
        return first
    second = look_up_name(new, version, facts, config, decision, True, (), since)
    problems = first.problems | second.problems
    if "no-source" not in first.problems & second.problems:
        problems -= {"no-source"}
    data = first.data | {
        "asked": [*dict.fromkeys(first.data["asked"] + second.data["asked"])],
        "advisories": first.data["advisories"] + second.data["advisories"],
        "unanswered": first.data["unanswered"] + second.data["unanswered"],
        "problems": sorted(problems),
    }
    lines = [*first.lines, "  Filed for its new name:", *(f"  {line}" for line in second.lines)]
    still_open = [*first.open_lines, "  Filed for its new name:", *(f"  {line}" for line in second.open_lines)]
    return Answer(problems, lines, first.found + second.found, first.failed or second.failed, still_open, data)


def look_up_name(
    key: str,
    version: str,
    facts: Table,
    config: Table,
    decision: Table,
    exists: bool = False,
    places: Collection[str] = (),
    since: datetime.date | None = None,
    pins: Iterable[str] = (),
) -> Answer:
    """What every source says. NO when any lists an advisory the decision doesn't accept, else UNSURE when
    a source failed, couldn't be compared, or none could answer. exists: we already know that this version does.
    places: where the project uses it, for what is accepted only somewhere. since: leaves out what was published before.
    pins: the commits really used, where the version is only a comment beside them."""
    ecosystem, name, title = key.split("/")[0], name_of(key), f"{key}@{version}"
    answers, notes, gaps = {}, [], []  # answers: source -> its reports

    def miss(source: str, error: Exception, text: str) -> None:
        gaps.append(Gap(source, written(key, version), reason_of(error), text))
        notes.append(text)

    try:
        other = next((pin for pin in sorted(pins) if pin != commit_of(name, version)), "")
    except ODD:  # no such tag
        other = min(pins)
    if other:
        notes.append(
            f"its commit {other[:12]} isn't the tag {version} of its comment, so it was asked about as that commit"
        )
        version = other
    if not facts.get("repository") and not feeds_of(key, facts)[0]:
        try:
            repository = repository_of(key, version, config)
            facts = facts | ({"repository": f"https://github.com/{repository}"} if repository else {})
        except ODD as error:
            text = f"nobody said where its repository is ({error})"
            if is_missing(error):
                notes.append(text)
            else:
                miss("registry", error, text)
    repositories, pages = feeds_of(key, facts)
    for url in config["osv_urls"] if ecosystem in config["osv_ecosystems"] else []:
        source = urllib.parse.urlsplit(url).netloc
        try:
            answers[source] = osv_reports(url, config["osv_ecosystems"][ecosystem], name, version)
        except ODD as error:
            miss(source, error, f"{source}: no answer ({error})")
    if not exists and answers and not any(answers.values()):  # OSV says the same about a misspelled name
        unknown = why_unknown(key, version, config)
        gaps += [Gap("registry", written(key, version), "unknown-version", unknown)] if unknown else []
        notes += [unknown] if unknown else []
    for url in config["osv_urls"] if ecosystem == "github" else []:
        source = urllib.parse.urlsplit(url).netloc
        try:
            commit = commit_of(name, version)
            reports = osv_commit_reports(url, name, commit) + action_reports(url, name, version)
            is_known = bool(reports) or is_action(name, commit)  # its reviewed list of actions is like npm's
        except ODD as error:
            miss(source, error, f"{source}: no answer ({error})")
            continue
        if is_known:
            answers[source] = reports
        else:  # it says the same about a commit it has never seen, so this isn't "clean"
            notes.append(f"{source}: lists nothing for commit {commit[:12]}, and may not know this repository")
    for repository in repositories:
        source = f"github.com/{repository}"
        try:
            reports, named = feed_reports(repository, key, version)
        except ODD as error:
            miss(source, error, f"{source}: no answer ({error})")
            old = kept_feed(repository)
            if not old:
                continue
            reports, named = feed_reports(repository, key, version, old[0])
            notes.append(f"{source}: shown is its answer of {old[1]}, which can't know what is new")
        if name in named:
            answers[source] = reports
            notes += [
                f"{source}: {each['id']} NOT affected, {each['evidence']}"
                for each in reports
                if each["affected"] is False and each["evidence"]
            ]
        elif named:
            notes.append(
                f"{source}: its advisories name other packages: {', '.join(sorted(named)[:5])}"
                f"{' ...' if len(named) > 5 else ''}"
            )
        else:  # it may publish them elsewhere, so this isn't "clean"
            notes.append(f"{source}: publishes no advisories there")
    if not repositories:
        notes.append("the project's own feed: unknown, set repository or feeds in its book entry")
    notes += [f"read by hand: {page}" for page in pages]

    lines, groups, found = [], [], []  # found: the same for --json
    harmless = set()  # the names of what is fixed, and no source says that it affects us
    settled = []  # what is shown of the advisories that a review cleared
    for group in same_advisory(answers):
        if any(each["affected"] is not False for _, each in group):
            if since and not any(is_since(each["published"], since) for _, each in group):
                continue
            cleared, more = reviews_of(group, key, version, config)
            notes += more
            if not cleared:
                groups.append(group)
                continue
            harmless |= {name for _, each in group for name in each["names"]}
            settled.append(f"  {group[0][1]['id']} [NOT AFFECTED, by GitHub's review] {group[0][1]['summary'] or ''}")
            settled += [f"    {source}: {says(each)}" for source, each in group]
            settled += [f"    {line}" for line in cleared]
            found.append(describe_advisory(group, answers) | {"cleared": True, "counts": False})
        elif any(each["fixes"] for _, each in group):  # else its range may only end where somebody last looked
            harmless |= {name for _, each in group for name in each["names"]}
    acceptances = decision.get("accepted", {})
    if not gaps:  # a source that didn't answer might have said "affected"
        notes += [
            f"{name} is accepted, but doesn't affect {version}: accept ... --drop it, unless another version needs it"
            for name in acceptances
            if name in harmless
        ]
    asked = ", ".join(answers) or "nobody could answer"
    window = f" published since {since}" if since else ""
    lines.append(f"Advisories for {title}: {len(groups) or 'none'}{window} (asked: {asked})")
    if places:
        shown = sorted(places)
        lines.append(f"  used in: {', '.join(shown[:5])}{f' and {len(shown) - 5} more' if len(shown) > 5 else ''}")
    problems = {"no-answer"} if gaps else set() if answers else {"no-source"}
    above, still_open = lines[1:], []
    for group in groups:
        start = len(lines)
        matching = {
            name: terms for name, terms in acceptances.items() if any(name in each["names"] for _, each in group)
        }
        lapses = [why_lapsed(terms, version, places) for terms in matching.values()]
        is_accepted = "" in lapses
        answered = [f"    {source}: {says(each)}" for source, each in group]
        silent = [source for source in answers if source not in {source for source, _ in group}]
        answered += [f"    {source}: doesn't list it for this version" for source in silent]
        disagree = silent or any(each["affected"] is not True for _, each in group)
        marks = " [accepted]" if is_accepted else "".join(f" [{why}]" for why in lapses)
        is_minor = is_below([each["severity"] for _, each in group], config["min_severity"])
        marks += f" [below {config['min_severity']}]" if is_minor else ""
        told = describe_advisory(group, answers)
        marks += " [MALWARE]" if told["malware"] else ""
        marks += " [SOURCES DISAGREE]" if disagree else ""
        when = f" (published {told['published']})" if told["published"] else ""
        lines.append(f"  {told['id']}{marks} {told['title']}{when}")
        lines += answered
        if not is_accepted and not is_minor:
            told["coming_fix"] = fix = coming_fix(key, version, group, decision, config)
            if fix:
                lines.append(
                    f"    its fix {fix['version']} is of {fix['released']}, and old enough on {fix['from']}. To accept it for as "
                    f'long: accept {written(key)} {told["id"]} "why" --until {fix["from"]}'
                )
        terms = next((terms for terms, lapse in zip(matching.values(), lapses, strict=True) if not lapse), None)
        found.append(told | {"accepted": terms, "lapsed": lapses, "counts": not is_accepted and not is_minor})
        if not is_accepted and not is_minor:
            problems.add("affected" if any(each["affected"] for _, each in group) else "unclear")
            still_open += lines[start:]
    count = sum(each["counts"] for each in found)
    still_open = [f"Open for {title}: {count} of {len(groups)}{window} (asked: {asked})", *above, *still_open]
    if problems & {"no-answer", "no-source"}:
        still_open += [f"  {note}" for note in notes]
    lines += settled + [f"  {note}" for note in notes]
    data = {
        "package": written(key),
        "version": version,
        "files": sorted(places),
        "asked": [*answers],
        "advisories": found,
        "unanswered": [gap._asdict() for gap in gaps],
        "problems": sorted(problems),
    }
    return Answer(problems, lines, len(groups), bool(gaps), still_open, data)


def describe_advisory(group: list[tuple[str, Table]], answers: Collection[str]) -> Table:
    """One advisory for --json, with what each source says of it."""
    said = {source: [each["affected"] for where, each in group if where == source] for source, _ in group}
    known = [each["severity"] for _, each in group if each["severity"] in SEVERITIES]
    names = sorted({name for _, each in group for name in each["names"]})
    return {
        "id": min((each["id"] for _, each in group), key=lambda text: (not text.startswith("GHSA"), text)),
        "ids": names,
        "title": next((each["summary"] for _, each in group if each["summary"]), ""),
        "severity": max(known, key=SEVERITIES.index, default="unknown"),
        "published": min((each["published"][:10] for _, each in group if each["published"]), default=None),
        "malware": any(name.startswith("MAL-") for name in names),
        "accepted": None,
        "lapsed": [],
        "cleared": False,
        "sources": {source: "not listed" for source in answers}
        | {source: VERDICTS[together(verdicts, all_of=False)] for source, verdicts in said.items()},
    }


def tell_tally(told: list[Table], result: Table, only_open: bool) -> None:
    """How many advisories there are, and how many of them are answered: nobody should count by hand."""
    counts = {}
    for package in told:
        for each in package["advisories"]:
            if not each["cleared"]:
                counts[each["id"]] = counts.get(each["id"], False) or each["counts"]
    open_ones = sum(counts.values())
    result["tally"] = {"advisories": len(counts), "answered": len(counts) - open_ones, "open": open_ones}
    if counts and not only_open:
        print(f"Advisories: {len(counts)}. Answered: {len(counts) - open_ones}, open: {open_ones}")


def is_since(published: str | None, since: datetime.date) -> bool:
    """True also when nobody says when it was published."""
    return not published or published[:10] >= since.isoformat()


def is_below(severities: list[str], least: str) -> bool:
    """Whether every source calls it less severe. An unknown severity isn't."""
    ranks = [SEVERITIES.index(each) if each in SEVERITIES else len(SEVERITIES) for each in severities]
    return bool(least) and max(ranks) < SEVERITIES.index(least)


def only_counted(options: argparse.Namespace, config: Table) -> set[str]:
    """What --open gives as a number: packages without a source, when the project only warns about them."""
    return {"no-source"} & set(config["warn_only"]) if options.open else set()


def tell_open(problems: set[str], result: Table, accepted_gaps: Collection[str] = ()) -> None:
    """The last line of --open, and the only one on a good day. So it says what was looked at, and what wasn't."""
    tally = result["tally"]
    count = f"Open: {tally['open']} of {tally['advisories']} advisories" if problems else "Nothing open"
    extras = [f"{result['asked']} versions", f"{tally['answered']} advisories answered"]
    without = sum(each.get("problems") == ["no-source"] for each in result["packages"])
    extras += [f"{without} without a source"] if without else []
    extras += [f"{len(result['private'])} private, so nobody was asked"] if result["private"] else []
    extras += [f"{len(accepted_gaps)} accepted in gradle_gaps"] if accepted_gaps else []
    print(f"{count} ({', '.join(extras)})")


def print_answer(answer: Answer, only_open: bool = False, counted: Collection[str] = ()) -> set[str]:
    if answer.problems.difference(counted) or not only_open:
        print("\n".join(map(harmless_text, answer.open_lines if only_open else answer.lines)))
    return answer.problems


def harmless_text(line: str) -> str:
    """One line without what a terminal or the log of GitHub Actions would obey: ::command:: or ##[command]."""
    line = re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+", " ", line).replace("##[", "## [")
    return re.sub(r"^(\s*)::", r"\1: :", line)


def verdict_of(problems: Iterable[str]) -> int:
    return worst({OK, *(PROBLEMS[problem][0] for problem in problems)})


def conclude(problems: set[str], config: Table, result: Table, counted: Collection[str] = ()) -> int:
    """The exit code, with a warning for each problem the project doesn't want to fail for."""
    warned = problems & set(config["warn_only"])
    result |= {"problems": sorted(problems), "warned": sorted(warned)}
    for problem in sorted(warned.difference(counted)):
        warn(f"{problem}: {PROBLEMS[problem][1]}. Read the output above")
    return verdict_of(problems - warned)


def warn(text: str) -> None:
    """Something to see although the exit code is 0. GitHub shows it on the run."""
    print(f"{'::warning::' if os.environ.get('GITHUB_ACTIONS') else 'WARNING '}{harmless_text(text)}")


def says(each: Table) -> str:
    verdict = {True: "affected", False: "NOT affected", None: "can't tell from its range and fix"}[each["affected"]]
    return ", ".join(filter(None, (f"{each['id']} {verdict}", each["details"], each.get("evidence"))))


def same_advisory(answers: dict[str, list[Table]]) -> list[list[tuple[str, Table]]]:
    """Groups the reports that share an id or alias: [[(source, report)]]."""
    groups = []
    for source, reports in answers.items():
        for each in reports:
            matching = [group for group in groups if any(each["names"] & other["names"] for _, other in group)]
            groups = [group for group in groups if group not in matching]
            groups.append([*(item for group in matching for item in group), (source, each)])
    return groups


def worst(verdicts: Iterable[int]) -> int:
    return NO if NO in verdicts else max(verdicts)


# --- The release: its age, and signs that somebody else made it


class Release(typing.NamedTuple):
    published: datetime.datetime | None = None  # None when we have no registry to ask or it doesn't say
    license: str = ""
    warnings: dict = {}  # name -> text; accept takes the name
    notes: tuple = ()


def look_up_release(key: str, version: str, config: Table) -> Release:
    ecosystem, name = key.split("/", 1)
    quoted = urllib.parse.quote(version, safe="")
    if ecosystem == "npm":
        return npm_release(fetch(f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}")[0], version)
    if ecosystem == "pypi":
        return pypi_release(
            fetch(f"https://pypi.org/pypi/{name}/{quoted}/json")[0],
            fetch(f"https://pypi.org/simple/{name}/")[0],
            version,
        )
    if ecosystem == "maven":
        kept = f"released {key}@{version}"  # a version there can't be published again
        known = moment(recall(kept).get("released"))
        found = known or maven_date(pom_path(name, version), config["maven_urls"])
        if found and not known:
            remember(kept, {"released": found.isoformat()})
        return Release(found)
    if ecosystem == "github":
        return Release(github_date("/".join(name.split("/")[:2]), version))
    return Release()


def github_date(repository: str, version: str) -> datetime.datetime | None:
    """7.0.1 may be tagged v7.0.1, and the other way round."""
    other = version[1:] if re.match(r"v\d", version) else f"v{version}"
    url = f"{GITHUB_API}repos/{repository}/releases/tags/"
    try:
        answer = fetch(url + urllib.parse.quote(version, safe=""))[0]
    except OSError as error:
        if not is_missing(error) or re.fullmatch(r"[0-9a-f]{40}", version):
            raise
        answer = fetch(url + urllib.parse.quote(other, safe=""))[0]
    return moment(answer.get("published_at"))


def moment(text: str | None) -> datetime.datetime | None:
    return datetime.datetime.fromisoformat(text) if text else None


def pom_path(name: str, version: str) -> str:
    group, artifact = name.split("/")
    quoted = urllib.parse.quote(version, safe="")
    return f"{group.replace('.', '/')}/{artifact}/{quoted}/{artifact}-{quoted}.pom"


def maven_date(path: str, urls: list[str]) -> datetime.datetime | None:
    problem = None
    for url in urls:
        try:
            modified = fetch(f"{url.rstrip('/')}/{path}", head=True)[1].get("Last-Modified")
        except OSError as error:
            problem = error
            continue
        return email.utils.parsedate_to_datetime(modified) if modified else None
    if problem:
        raise problem
    return None


def npm_release(package: Table, version: str) -> Release:
    times, versions = package.get("time", {}), package.get("versions", {})
    published = times.get(version)
    ours = versions.get(version, {})
    earlier = [each for each in versions if published and times.get(each, published) < published]
    previous = newest_below(version, earlier)
    before = versions.get(previous, {})
    warnings, notes = {}, []
    if ours.get("deprecated"):
        warnings["deprecated"] = str(ours["deprecated"])
    script, old = npm_install_script(ours), npm_install_script(before)
    if script and previous and script != old:
        warnings["install-script"] = f"installing now runs: {script}. In {previous}: {old or 'nothing'}"
    elif script:
        notes.append(f"installing runs: {script}{f', the same as {previous}' if previous else ''}")
    publisher = ours.get("_npmUser", {}).get("name")
    publishers = {versions[each].get("_npmUser", {}).get("name") for each in earlier} - {None}
    if publisher and publishers and publisher not in publishers:
        warnings["publisher"] = f"published by {publisher}, who published none of the {len(earlier)} earlier versions"
    if before.get("dist", {}).get("attestations") and not ours.get("dist", {}).get("attestations"):
        warnings["provenance"] = f"no proof of which source and build made it, unlike {previous}"
    stated = ours.get("license")
    return Release(moment(published), stated if isinstance(stated, str) else "", warnings, tuple(notes))


def npm_install_script(package: Table) -> str:
    scripts = package.get("scripts") or {}
    return "; ".join(scripts[name] for name in ("preinstall", "install", "postinstall") if scripts.get(name))


def pypi_release(release: Table, project: Table, version: str) -> Release:
    info, files = release.get("info", {}), {}
    for file in project.get("files", []):
        files.setdefault(version_in_file(file["filename"]), []).append(file)
    published = max((file["upload_time_iso_8601"] for file in release["urls"]), default=None)
    previous = newest_below(version, [each for each in files if each])
    ours, before = files.get(version, []), files.get(previous, [])
    warnings, notes = {}, []
    if info.get("yanked"):
        warnings["yanked"] = f"yanked by its authors: {info.get('yanked_reason') or 'no reason given'}"
    status = project.get("project-status", {})
    if status.get("status", "active") != "active":
        why = status.get("reason") or "no reason given"
        warnings[status["status"]] = f"PyPI says the project is {status['status']}: {why}"
    if ours and not has_wheel(ours):
        text = "only a source archive, so installing runs its build script"
        if has_wheel(before):
            warnings["install-script"] = f"{text}, unlike {previous}"
        else:
            notes.append(text)
    if before and all(file.get("provenance") for file in before) and not all(file.get("provenance") for file in ours):
        warnings["provenance"] = f"no proof of which source and build made it, unlike {previous}"
    return Release(moment(published), info.get("license_expression") or "", warnings, tuple(notes))


def version_in_file(name: str) -> str | None:
    """a-1.2-py3-none-any.whl and a-1.2.tar.gz -> 1.2"""
    if name.endswith(".whl"):
        return name.split("-")[1]
    match = re.fullmatch(r".+-([^-]+)\.(?:tar\.\w+|tgz|zip)", name)
    return match[1] if match else None


def has_wheel(files: list[Table]) -> bool:
    return any(file["filename"].endswith(".whl") for file in files)


PRE_RELEASE = (
    r"(?i)(^|[\d.+-])(alpha|beta|a|b|rc|cr|m|milestone|snapshot|dev|pre|preview|ea|next|canary|nightly)([\d.+-]|$)"
)


def is_full(version: str) -> bool:
    """Whether it is meant for everybody: 1.5 and guava's 33.4.0-jre, not 1.5-rc1."""
    parts = number(version)
    return parts is not None and not (parts[1] and re.search(PRE_RELEASE, version))


def variant(version: str) -> str:
    """'33.4.0-jre' -> 'jre': guava makes each version twice."""
    found = re.fullmatch(r"v?[\d.]+[-.]([A-Za-z]+)", version)
    return found[1].lower() if found and is_full(version) else ""


def newest_below(version: str, others: Iterable[str]) -> str | None:
    """The highest full release lower than this one: 1.9.5, not 2.3, comes before 1.9.6."""
    ours = number(version)
    known = [(number(each), each) for each in others]
    below = [(theirs[0], each) for theirs, each in known if ours and theirs and not theirs[1] and theirs[0] < ours[0]]
    return max(below)[1] if below else None


def look_up_project(repository: str, facts: Table, release: Release, config: Table) -> dict[str, str]:
    """Warnings on the project itself, from its GitHub repository."""
    answer = fetch(f"{GITHUB_API}repos/{repository}")[0]
    warnings = {}
    if answer.get("archived"):
        warnings["archived"] = f"github.com/{repository} is archived: nobody will fix it"
    actual = answer.get("full_name") or repository
    if actual.lower() != repository.lower():
        warnings["moved"] = f"github.com/{repository} is now {actual}. If that is right, set repository"
    pushed = moment(answer.get("pushed_at"))
    if pushed and (datetime.datetime.now(datetime.UTC) - pushed).days > config["abandoned_days"]:
        warnings["abandoned"] = f"nobody has pushed to github.com/{repository} since {pushed.date()}"
    stated = release.license or (answer.get("license") or {}).get("spdx_id") or ""
    recorded = facts.get("license", "")
    if recorded and stated not in ("", "NOASSERTION") and stated.strip("()").lower() not in recorded.lower():
        warnings["license"] = f"its license is now {stated}, and we have written down {recorded}"
    return warnings


def report_warnings(warnings: dict[str, str], accepted: Iterable[str], result: Table) -> int:
    verdicts = {OK}
    for name, text in warnings.items():
        result["warnings"].append({"name": name, "text": text, "accepted": name in accepted})
        print(f"Warning {name}{' [accepted]' if name in accepted else ''}: {text}")
        if name not in accepted:
            verdicts.add(NO if name in ("yanked", "quarantined") else UNSURE)
    return worst(verdicts)


def report_age(
    key: str, version: str, decision: Table, config: Table, release: Release, problem: str, result: Table
) -> int:
    """NO while the release is too new, UNSURE when nobody says how old it is."""
    reason = decision.get("early", {}).get(version)
    result["released"], result["early"] = release.published and release.published.date(), reason
    if reason:
        print(f"Age: allowed early: {reason}")
        return OK
    wait = decision.get("min_age_days", config["min_age_days"])
    if not wait:
        print("Age: no wait is set")
        return OK
    if not release.published:
        problem = problem or "no registry says when it was released"
        print(f"Age: {problem}. Look it up: it must be {wait} days old")
        return UNSURE
    released = release.published
    age = days_since(released)
    wait, why = waiting_time(key, version, decision, config, age)
    result |= {"age_days": age, "must_be_days": wait}
    print(f"Age: {age} days, released {released.date()}, must be {wait}{why}")
    if age >= wait:
        return OK
    print(f"Too new: wait until {released.date() + datetime.timedelta(wait)}")
    return NO


def days_since(moment: datetime.datetime) -> int:
    return (datetime.datetime.now(datetime.UTC) - moment).days


def waiting_time(key: str, version: str, decision: Table, config: Table, age: int) -> tuple[int, str]:
    """(days, why they are fewer than usual)"""
    wait = decision.get("min_age_days", config["min_age_days"])
    if age < wait and config["critical_age_days"] < wait:
        fixed = critical_fixes(key, version, config)
        if fixed:
            return config["critical_age_days"], f", the shorter wait: it fixes critical {', '.join(fixed)}"
    return wait, ""


@functools.cache  # several advisories have the same fix
def released_on(key: str, version: str, maven_urls: tuple[str, ...]) -> datetime.datetime | None:
    return look_up_release(key, version, {"maven_urls": [*maven_urls]}).published


def coming_fix(key: str, version: str, group: list[tuple[str, Table]], decision: Table, config: Table) -> Table | None:
    """The lowest fix above our version, when it is still too new to take, and the day it can be taken."""
    ours = number(version)
    fixes = {fix: number(fix) for _, each in group for fix in each["fixes"] if is_full(fix)}
    above = [(theirs[0], fix) for fix, theirs in fixes.items() if ours and theirs and theirs[0] > ours[0]]
    if not above:
        return None
    fix = min(above)[1]
    if fix in decision.get("early", {}):
        return None
    try:
        released = released_on(key, fix, tuple(config["maven_urls"]))
    except ODD:
        return None  # only a hint: the advisory counts anyway, and check says more about the fix
    if not released:
        return None
    wait = waiting_time(key, fix, decision, config, days_since(released))[0]
    if days_since(released) >= wait:
        return None
    return {"version": fix, "released": released.date(), "from": released.date() + datetime.timedelta(wait)}


def critical_fixes(key: str, version: str, config: Table) -> list[str]:
    """The critical advisories this very version fixes, by the OSV databases alone. Whoever hijacks a project could also
    write its feed, so that one can't shorten the wait."""
    ecosystem = config["osv_ecosystems"].get(key.split("/")[0])
    found = set()
    for url in config["osv_urls"] if ecosystem else []:
        try:
            reports = osv_reports(url, ecosystem, name_of(key), None)
        except (OSError, ValueError):
            continue  # then the full wait stands
        found |= {
            each["id"]
            for each in reports
            if each["severity"] == "critical" and number(version) in [number(fix) for fix in each["fixes"]]
        }
    return sorted(found) if number(version) else []


# --- Which versions there are, and the newest that may be taken


def releases_of(key: str, config: Table, every: bool = False) -> dict[str, datetime.datetime | None]:
    """{version: its date, None when only a further question tells}. Without every, none that was withdrawn, advised against
    or called a pre-release by its registry."""
    ecosystem, name = key.split("/", 1)
    if ecosystem == "npm":
        package = fetch(f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}")[0]
        latest = number(package.get("dist-tags", {}).get("latest", ""))
        times = package.get("time", {})
        return {
            each: moment(times.get(each))
            for each, about in package["versions"].items()
            # What is above latest was published for a few to try
            if every or not (about.get("deprecated") or (latest and (number(each) or latest)[0] > latest[0]))
        }
    if ecosystem == "pypi":
        found = {}
        for file in fetch(f"https://pypi.org/simple/{name}/")[0]["files"]:
            version = version_in_file(file["filename"])
            if version and (every or not file.get("yanked")):
                found[version] = max(filter(None, (found.get(version), moment(file.get("upload-time")))), default=None)
        return found
    if ecosystem == "maven":
        problem: Exception = DepbookError("no repository is set")
        for url in config["maven_urls"]:
            address = (
                f"{url.rstrip('/')}/{name.split('/')[0].replace('.', '/')}/{name.split('/')[1]}/maven-metadata.xml"
            )
            try:
                listed = xml.etree.ElementTree.fromstring(fetch(address, text=True)[0])
            except (OSError, xml.etree.ElementTree.ParseError) as error:
                problem = error
                continue
            return {each.text: None for each in listed.findall("versioning/versions/version") if each.text}
        raise OSError(problem)
    if ecosystem == "github":
        releases = fetch(f"{GITHUB_API}repos/{'/'.join(name.split('/')[:2])}/releases?per_page=100")[0]
        return {
            each["tag_name"]: moment(each.get("published_at"))
            for each in releases
            if not each.get("draft") and (every or not each.get("prerelease"))
        }
    raise DepbookError(f"depbook knows no registry of {ecosystem}: packages, so nobody can list its versions")


NEWEST_TRIES = 20  # each may cost several questions


def newest(options: argparse.Namespace) -> int:
    """The newest version that is old enough and has no open advisory. It approves nothing."""
    key, version = parse_package(options.package)
    if version:
        raise DepbookError("Leave the version out. For a range: --versions")
    project = find_project()
    config, decisions = load_config(project), load_decisions(project)
    decision, facts = decisions.get(decided_in(decisions, key), {}), facts_for(project, config, decisions, key)
    asked = asked_as(key, facts)
    result = options.result
    result |= {
        "package": written(key),
        "version": None,
        "released": None,
        "waiting": None,
        "left_out": [],
        "unanswered": [],
    }

    def cannot_tell(text: str) -> int:
        result["unanswered"].append(text)
        print(harmless_text(f"UNSURE {text}"))
        return UNSURE

    if is_private(key, config) or is_private(asked, config):
        return cannot_tell(f"{written(key)} is private here, so nobody was asked")
    try:
        dates = releases_of(asked, config)
    except ODD as error:
        return cannot_tell(f"no list of versions ({error})")
    specs = options.versions or []

    def bare(text: str) -> str:
        return re.sub(r"(?<=[0-9])[-.][A-Za-z]+", "", text)  # 32.0-jre is compared as 32.0

    fitting = [
        each
        for each in dates
        if is_full(each) and (not specs or any(in_range(bare(each), bare(spec)) for spec in specs))
    ]
    ours = [*decision.get("versions", []), facts.get("reviewed", "")]
    kinds = {variant(re.sub(r"[\s\[\](),~^<>=]", "", each)) for each in ours} - {""}
    fitting = [each for each in fitting if variant(each) in kinds] if kinds else fitting  # -android stays -android
    in_order = sorted(fitting, key=lambda each: ((number(each) or ((),))[0], variant(each)), reverse=True)
    for each in in_order[:NEWEST_TRIES]:
        try:
            released = dates[each] or look_up_release(asked, each, config).published
        except ODD as error:
            return cannot_tell(f"nobody said when {each} was released ({error})")
        if not released:
            return cannot_tell(f"nobody says when {each} was released")
        wait = waiting_time(asked, each, decision, config, days_since(released))[0]
        if days_since(released) < wait and each not in decision.get("early", {}):
            day = released.date() + datetime.timedelta(wait)
            if not result["waiting"]:
                result["waiting"] = {"version": each, "from": day}
                print(f"{each} is newer, and old enough on {day}")
            continue
        answer = look_up_advisories(asked, each, facts, config, decision, exists=True)
        if answer.failed:
            print_answer(answer)
            return cannot_tell(f"not every source answered about {each}")
        counting = [advisory["id"] for advisory in answer.data["advisories"] if advisory["counts"]]
        if counting:
            result["left_out"].append({"version": each, "advisories": counting})
            print(f"{each} is left out: {', '.join(counting)}")
            continue
        result |= {"version": each, "released": released.date()}
        sources_asked = ", ".join(answer.data["asked"])
        print(
            f"{written(key, each)}: released {released.date()}, no open advisory (asked: {sources_asked or 'nobody could answer'})"
        )
        print(f"Next: check {written(key, each)}, which also looks for signs of a hijack")
        return OK if sources_asked else UNSURE
    print(f"None of the {min(len(fitting), NEWEST_TRIES)} newest versions will do, of {len(fitting)}")
    return NO if len(fitting) <= NEWEST_TRIES else UNSURE


# --- Is a copied file the published one? The archives are read in memory, and nothing in them runs

ARCHIVE_LIMIT = 300_000_000  # bytes, unpacked: a small archive can hold a huge one
COMPARE_TRIES = 40  # versions, each a download
COMPARE_AT_A_TIME = 8  # each is held in memory
SHOWN_LINES = 40


def archives_of(key: str, version: str, config: Table) -> list[tuple[str, bytes]]:
    """[(name, content)] of what the registry has for a version, each as its registry's checksum says."""
    ecosystem, name = key.split("/", 1)
    quoted = urllib.parse.quote(version, safe="")
    if ecosystem == "npm":
        dist = fetch(f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}/{quoted}")[0]["dist"]
        algorithm, _, text = (dist.get("integrity") or "").split(" ")[0].partition("-")
        wanted = base64.b64decode(text).hex() if text else dist["shasum"]
        return [download(dist["tarball"], algorithm or "sha1", wanted)]
    if ecosystem == "pypi":
        files = fetch(f"https://pypi.org/pypi/{name}/{quoted}/json")[0]["urls"]
        wheels = [file for file in files if file["filename"].endswith(".whl")][:1]
        packed = [file for file in files if file["filename"].endswith((".tar.gz", ".zip"))][:1]
        return [download(file["url"], "sha256", file["digests"]["sha256"]) for file in wheels + packed]
    if ecosystem == "maven":
        problem: Exception = DepbookError("no repository is set")
        for url in config["maven_urls"]:
            address = f"{url.rstrip('/')}/{pom_path(name, version).removesuffix('.pom')}.jar"
            try:
                return [download(address, "sha1", fetch(f"{address}.sha1", text=True)[0].split()[0])]
            except OSError as error:
                problem = error
        raise OSError(problem)
    if ecosystem == "github":  # packed anew for each question, so it has no checksum
        repository = "/".join(name.split("/")[:2])
        address = f"{GITHUB_API}repos/{repository}/tarball/{commit_of(repository, version)}"
        return [(f"github.com/{repository}@{version}", fetch(address, raw=True)[0])]
    raise DepbookError(
        f"depbook knows no registry of {ecosystem}: packages. Name one in its facts: set package=npm:..."
    )


def download(address: str, algorithm: str, wanted: str) -> tuple[str, bytes]:
    if not address.startswith("https://") or algorithm not in ("sha1", "sha256", "sha384", "sha512"):
        raise ValueError(f"{address}: neither https nor a checksum we know")
    content = fetch(address, raw=True)[0]
    if hashlib.new(algorithm, content, usedforsecurity=False).hexdigest() != wanted.lower():
        raise ValueError(f"{address} isn't what its registry's checksum says")
    return address.rsplit("/", 1)[-1], content


def files_in(content: bytes) -> Iterator[tuple[str, bytes]]:
    if content[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if sum(each.file_size for each in archive.infolist()) > ARCHIVE_LIMIT:
                raise ValueError("too large when unpacked")
            yield from ((each.filename, archive.read(each)) for each in archive.infolist() if not each.is_dir())
        return
    with gzip.open(io.BytesIO(content)) as packed:
        unpacked = packed.read(ARCHIVE_LIMIT + 1)
    if len(unpacked) > ARCHIVE_LIMIT:
        raise ValueError("too large when unpacked")
    with tarfile.open(fileobj=io.BytesIO(unpacked), mode="r:") as archive:
        for each in archive:
            file = archive.extractfile(each) if each.isfile() else None
            if file:
                yield each.name, file.read()


def plain_lines(content: bytes) -> list[str]:
    """Without what a checkout, an editor or a build tool changes and no program minds."""
    text = content.decode("utf-8", "replace").removeprefix("\ufeff")
    text = re.sub(r"(//|/\*)[#@] ?sourceMappingURL=[^\r\n]*", "", text)
    return [line.rstrip() for line in text.replace("\r\n", "\n").rstrip().split("\n")]


def bare_name(path: str) -> str:
    """'web/jquery-3.5.1.min.js' -> 'jquery.min.js'"""
    return re.sub(r"[-._@]v?\d+(\.\d+)+", "", path.rsplit("/", 1)[-1]).lower()


def compare_with(ours: bytes, file: str, key: str, version: str, config: Table, in_detail: bool) -> Table:
    """How a file differs from the one published in a version: verdict same, nearly the same, different or not found.
    in_detail: also in which lines, which takes seconds."""
    suffix, lines, is_text = Path(file).suffix, plain_lines(ours), b"\0" not in ours
    result = {"verdict": "not found", "version": version, "published": None, "lines": [], "alike": 0.0}
    closest: tuple[tuple[bool, float], str, list[str]] | None = None
    for archive, content in archives_of(key, version, config):
        if content == ours:
            return result | {"verdict": "same", "published": archive}
        for name, theirs in files_in(content):
            if not name.endswith(suffix):
                continue
            if theirs == ours:
                return result | {"verdict": "same", "published": f"{archive}: {name}"}
            if not is_text or b"\0" in theirs:
                continue
            others = plain_lines(theirs)
            if others == lines:
                result |= {"verdict": "nearly the same", "published": f"{archive}: {name}"}
            shared = len({*lines} & {*others}) / max(len({*lines}), len({*others}))
            rank = (bare_name(name) == bare_name(file), shared)
            if (rank[0] or shared > 0.3) and (not closest or rank > closest[0]):
                closest = rank, f"{archive}: {name}", others
    if result["published"] or not closest:
        return result
    about = {"verdict": "different", "published": closest[1], "alike": round(closest[0][1], 4)}
    return result | about | {"lines": differing(closest[2], lines) if in_detail else []}


def differing(theirs: list[str], ours: list[str]) -> list[str]:
    """The lines that differ, - theirs and + ours. Of a long one, as in a minified file, only the part around it."""
    if len(theirs) + len(ours) > 40_000:
        return ["too many lines to say which differ"]
    found = []
    for kind, start, end, first, last in difflib.SequenceMatcher(None, theirs, ours, autojunk=False).get_opcodes():
        if kind == "equal":
            continue
        for place, (old, new) in enumerate(itertools.zip_longest(theirs[start:end], ours[first:last]), 1):
            at = max(0, len(os.path.commonprefix([old or "", new or ""])) - 40) if old and new else 0
            found += [f"-{start + place}: {old[at : at + 160]}"] if old is not None else []
            found += [f"+{first + place}: {new[at : at + 160]}"] if new is not None else []
    return found


def compare_file(package: str, version: str | None, file: str) -> Table:
    """The comparison with one version, or with those published until one fits. version is None when nobody could compare."""
    project = find_project()
    config, (key, named) = load_config(project), parse_package(package)
    version = version or named
    decisions = load_decisions(project)
    facts = facts_for(project, config, decisions, key)
    asked = asked_as(key, facts)
    if is_private(key, config) or is_private(asked, config):
        raise DepbookError(f"{written(key)} is private here, so nobody was asked")
    ours = (project.parent / file).read_bytes()
    result: Table = {"package": written(key), "file": file, "verdict": "can't tell", "version": None, "published": None}
    result |= {"lines": [], "stated": None, "closest": None, "tried": 0, "versions": 1}
    result |= {"unanswered": []}
    if version:
        wanted = [version]
    else:
        try:
            known = releases_of(asked, config, every=True)
        except ODD as error:
            return result | {"unanswered": [f"no list of versions ({error})"]}
        in_order = sorted(known, key=lambda each: number(each) or ((), True), reverse=True)
        head = ours[:3000].decode("utf-8", "replace") + f" {file}"
        stated = [each for each in in_order if re.search(rf"(?<![\w.])v?{re.escape(each)}(?![\w-]|\.\d)", head)]
        approved = [each for each in decisions.get(decided_in(decisions, key), {}).get("versions", []) if each in known]
        likely = [*dict.fromkeys(stated + approved)]
        near = in_order.index(likely[0]) if likely else 0
        wanted = [*dict.fromkeys(likely + sorted(in_order, key=lambda each: abs(in_order.index(each) - near)))]
        result |= {"stated": stated[0] if stated else None, "versions": len(wanted)}
    wanted = wanted[:COMPARE_TRIES]

    def look(each: str) -> Table | str:
        try:
            return compare_with(ours, file, asked, each, config, bool(version))
        except (*ODD, EOFError, zipfile.BadZipFile, tarfile.TarError, zlib.error) as error:
            return f"{written(asked, each)}: {error}"

    alike = 0.0
    for start in range(0, len(wanted), COMPARE_AT_A_TIME):
        with concurrent.futures.ThreadPoolExecutor(COMPARE_AT_A_TIME) as pool:
            answers = [*pool.map(look, wanted[start : start + COMPARE_AT_A_TIME])]
        for found in answers:
            if isinstance(found, str):
                result["unanswered"].append(found)
                continue
            result["tried"] += 1
            if version:
                return result | found | ({"version": None} if found["verdict"] == "not found" else {})
            if found["verdict"] in ("same", "nearly the same"):
                return result | found
            if found["alike"] > alike:
                alike, result["closest"] = found["alike"], found["version"]
    return result | ({"verdict": "none"} if result["tried"] == result["versions"] else {})


def print_comparison(found: Table) -> int:
    verdict, name = found["verdict"], f"{found['package']}{'@' + found['version'] if found['version'] else ''}"
    for text in found["unanswered"]:
        print(harmless_text(f"UNSURE {text}"))
    if found["stated"] and not found["unanswered"] and found["version"] not in (None, found["stated"]):
        print(f"{found['file']} names {found['stated']} in its first lines, but isn't the file of that version")
    if verdict in ("same", "nearly the same"):
        but = (
            ""
            if verdict == "same"
            else ", but for line ends, spaces at the ends of lines or the comment on its source map"
        )
        print(harmless_text(f"{found['file']} is the same as in {name}{but}. There: {found['published']}"))
        return OK
    if verdict == "different":
        print(harmless_text(f"{found['file']} differs from {name}: a patch, or tampering. There: {found['published']}"))
        shown = found["lines"][:SHOWN_LINES]
        print("\n".join(harmless_text(f"  {line}") for line in shown))
        if len(found["lines"]) > len(shown):
            print(f"  and {len(found['lines']) - len(shown)} more lines")
        return NO
    if found["closest"]:
        name = f"{found['package']}@{found['closest']}"
        print(f"Closest is {found['closest']}. To see what differs: compare {name} {found['file']}")
    if verdict == "none":
        print(f"{found['file']} is in none of the {found['versions']} versions published")
        return NO
    if verdict == "not found":
        print(f"No file like {found['file']} is in what was published")
        return UNSURE
    print(
        f"Can't tell: compared with {found['tried']} of {found['versions']} versions. Name the version to look at one"
    )
    return UNSURE


def compare(options: argparse.Namespace) -> int:
    found = compare_file(options.package, None, parse_places([options.file])[0])
    options.result |= found
    return print_comparison(found)


# --- What the project uses: its own files, and for Gradle what Gradle itself resolves


class Declared(typing.NamedTuple):
    """A dependency one of the project's files names."""

    key: str
    spec: str | None  # as written; None when the file leaves it to something else, such as a BOM
    source: str
    label: str = ""  # an action's version, from the comment after its commit


class Foreign(typing.NamedTuple):
    """A package that a lock file takes from elsewhere than its registry."""

    key: str
    version: str
    host: str
    file: str


class Usage:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.declared: list[Declared] = []
        self.notes: list[str] = []  # what nobody could read
        self.locks: list[tuple[str, Path, dict[str, set[str]]]] = []  # (ecosystem, folder, {key: {version}})
        self.own: set[str | None] = set()  # the project's own packages, which nobody needs to approve
        self.gradle_blocked: list[str] = []  # what only Gradle can tell, so nobody can say whether it is approved
        self.gradle_risks: list[str] = []  # what makes running it unsafe
        self.gradle_ran = False
        self.added: set[str | None] = set()  # what Gradle's plugins declare on their own
        self.places: dict[Keyed, set[str]] = {}  # (key, version) -> the lock files or Gradle projects that have it
        self.loaded: list[tuple[str, str, str]] = []  # (file, address, tag): what a page loads from elsewhere
        self.vendored: list[str] = []  # other people's files, copied into the project
        self.perhaps_copied: list[str] = []  # scripts and styles that name a version and an owner in their first lines
        self.decided_as: dict[Keyed, str] = {}  # what a pinned file is asked about -> the entry that pins it
        self.foreign: list[Foreign] = []
        self.settings: list[tuple[str, str, str]] = []  # (file, name, version): cxfVersion = "4.0.1" in a Gradle file
        self.referenced: set[str] = set()  # names of versions that a Gradle file uses, so they are constants
        self.builds: list[Table] = []  # what Gradle resolved, by project, to be kept for stats
        self.runtime: set[Keyed] = set()  # what Gradle says gets into the product
        self.unsorted: dict[Keyed, set[str]] = {}  # what may: the configurations that have it
        self.resolved: set[Keyed] = set()  # all that Gradle has
        self.runtime_gaps: dict[str, None] = {}  # why something may be missing on those classpaths
        self.configurations: set[str] = set()  # those of Gradle that have a library, or miss one
        self.lost_in: set[str] = set()  # those that miss one
        self.accepted_gaps: dict[str, None] = {}  # what Gradle couldn't resolve where the project allows that
        self.pins: dict[Keyed, set[str]] = {}  # (an action, the version in its comment) -> the commits really used

    def name(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def declare(self, ecosystem: str, name: str, spec: str | None, path: Path, label: str = "") -> None:
        key = self.key(ecosystem, name, path)
        if key:
            self.declared.append(Declared(key, (spec or "").strip() or None, self.name(path), label))

    def lock(self, ecosystem: str, path: Path, releases: Iterable[tuple[str, str | None]], place: str = "") -> None:
        versions = {}
        for name, version in releases:
            key = self.key(ecosystem, name, path)
            if key and version:
                versions.setdefault(key, set()).add(version)
                self.places.setdefault((key, version), set()).add(place or self.name(path))
        self.locks.append((ecosystem, path.parent, versions))

    def places_of(self, each: Declared, version: str) -> list[str]:
        """Where a declared version is used: Gradle knows the projects, else it is the file that names it."""
        if each.key.startswith("maven/") and self.gradle_ran:
            return sorted(self.places.get((each.key, version), {each.source}))
        return [each.source]

    def key(self, ecosystem: str, name: str, path: Path) -> str | None:
        try:
            return parse_package(f"{ecosystem}:{name}")[0]
        except DepbookError:
            self.notes.append(f"{self.name(path)}: can't read the name {name}")
            return None

    def locked(self, ecosystem: str, folder: Path) -> dict[str, set[str]]:
        """{key: {version}} of the nearest lock files at the folder or above, else of them all."""
        locks = [(where, versions) for name, where, versions in self.locks if name == ecosystem]
        above = [where for where, _ in locks if folder.is_relative_to(where)]
        nearest = max(above, key=lambda where: len(where.parts), default=None)
        merged = {}
        for where, versions in locks:
            if nearest in (None, where):
                for key, each in versions.items():
                    merged.setdefault(key, set()).update(each)
        return merged

    def versions_of(self, each: Declared) -> set[str]:
        """The versions really used, as far as the files and Gradle say; empty when they don't."""
        ecosystem = each.key.split("/")[0]
        if each.spec and (ecosystem in ("github", "generic", "docker") or is_address(each.spec)):
            return {each.spec}
        if each.label:  # versions_in: no lock file and no Gradle knows of it
            return {each.label}
        found = self.locked(ecosystem, (self.root / each.source).parent).get(each.key, set())
        # A lock file can hold several, some of them only for other packages. Gradle's may differ from what was asked
        matching = {version for version in found if each.spec and in_range(version, each.spec) is not False}
        if ecosystem != "maven" and matching:
            return matching
        exact = exact_version(ecosystem, each.spec)
        return found or ({exact} if exact else set())


def is_address(spec: str) -> bool:
    """Whether it comes from a URL or a repository and not from the registry."""
    return bool(re.search(r"://|^git@|^[\w.-]+/[\w.-]+|^(github|gitlab|bitbucket|gist):", spec))


def exact_version(ecosystem: str, spec: str | None) -> str | None:
    if not spec:
        return None
    if ecosystem == "pypi":
        spec = spec.lstrip("= ") if spec.startswith("==") and "," not in spec else ""
    if ecosystem == "npm" and spec.count(".") < 2:  # 7.3 is a range there
        return None
    return spec if number(spec) else None


def project_files(root: Path, ignored: Iterable[str]) -> Iterator[str]:
    """The project's files as from its root, without build output, hidden folders but .github, submodules, or
    audit_ignore's. Text, as Path is slow at making names: many seconds for thousands of files."""
    ignored = {each.replace("\\", "/").strip("/") for each in ignored}
    for folder, folders, files in os.walk(root):
        here, inside = Path(folder), folder[len(str(root)) :].replace("\\", "/").strip("/")
        start = f"{inside}/" if inside else ""
        folders[:] = sorted(
            name
            for name in folders
            if (name == ".github" or not name.startswith("."))
            and name not in ("node_modules", "build", "dist", "target", "__pycache__")
            and not (here / name / ".git").exists()
            and not (here / name / "pyvenv.cfg").exists()
            and f"{start}{name}" not in ignored
        )
        yield from (f"{start}{name}" for name in sorted(files) if f"{start}{name}" not in ignored)


def read_usage(project: Path, config: Table, places: Collection[str] = ()) -> Usage:
    """What the project's files say, or only those in some places. Runs nothing."""
    usage = Usage(project.parent)
    names = [name for name in project_files(usage.root, config["audit_ignore"]) if not places or is_in(name, places)]
    for name in names:
        reader = next((run for pattern, run in READERS if re.fullmatch(pattern, name)), None)
        if not reader:
            continue
        try:
            reader(usage.root / name, usage, config)
        except (DepbookError, ValueError, LookupError, TypeError, AttributeError, OSError) as error:
            usage.notes.append(f"{name}: can't read it ({type(error).__name__}: {error})")
    for line in config["versions_in"]:
        read_versions_in(line, names, usage, bool(places))
    usage.declared = [each for each in dict.fromkeys(usage.declared) if each.key not in usage.own]
    return usage


def read_versions_in(line: str, names: list[str], usage: Usage, is_part: bool) -> None:
    """Versions that a build plugin takes as a setting, which no reader knows of."""
    package, pattern, expression = parse_versions_in(line)
    ecosystem, _, name = package.partition(":")
    found = [
        (usage.root / file, version)
        for file in names
        if fnmatch.fnmatchcase(file, pattern)
        for version in re.findall(
            expression, (usage.root / file).read_text(encoding="utf-8", errors="replace"), re.MULTILINE
        )
    ]
    for path, version in found:
        usage.declare(ecosystem, name, version, path, version)
    if not found and not is_part:
        usage.notes.append(f"versions_in: {pattern} has no version of {package}")


# What no package manager installs


def declare_image(text: str, path: Path, usage: Usage) -> None:
    """node:22-slim@sha256:...: a name, a tag, and a digest, the only part that can't be moved."""
    match = re.fullmatch(r"([\w.-]+(?::\d+(?=/))?(?:/[\w.-]+)*?)(?::([\w.-]+))?(?:@(sha256:[0-9a-f]{64}))?", text)
    if not match:
        usage.notes.append(f"{usage.name(path)}: can't read the image {text}")
        return
    name = re.sub(r"^(docker\.io/)?(library/)?", "", match[1])
    usage.declare("docker", name, match[3] or match[2] or "latest", path, match[2] or "")


def read_dockerfile(path: Path, usage: Usage, _: Table) -> None:
    text = re.sub(r"\\\n", " ", re.sub(r"^\s*#.*\n", "", read(path), flags=re.MULTILINE))
    known, stages = {}, {"scratch"}
    for line in text.splitlines():
        default = re.match(r"\s*ARG\s+(\w+)=(\S+)", line, re.IGNORECASE)
        if default:
            known[default[1]] = default[2].strip("\"'")
        base = re.match(r"\s*FROM\s+(?:--\S+\s+)*(\S+)(?:\s+AS\s+(\S+))?", line, re.IGNORECASE)
        copied = re.match(r"\s*(?:COPY|ADD)\s.*?--from=(\S+)", line, re.IGNORECASE)
        mounted = re.findall(r"--mount=\S*?\bfrom=([^\s,]+)", line)
        for image in filter(None, (base and base[1], copied and copied[1], *mounted)):
            image = re.sub(r"\$\{?(\w+)(?::-([^}]*))?}?", lambda name: known.get(name[1]) or name[2] or name[0], image)
            if "$" in image:
                usage.notes.append(f"{usage.name(path)}: {image} comes from outside the file. Pin it where it is set")
            elif image.lower() not in stages and not image.isdecimal():
                declare_image(image, path, usage)
        if base and base[2]:
            stages.add(base[2].lower())


def read_page(path: Path, usage: Usage, _: Table) -> None:
    text = re.sub(r"<!--.*?-->", "", path.read_text(encoding="utf-8", errors="replace"), flags=re.DOTALL)
    page = Page()
    page.feed(text)
    page.close()
    found = page.found  # and what a template hides from a browser's eye
    for tag in re.findall(r"<(?:script|link)\b[^>]*>", text, re.IGNORECASE):
        address = re.search(r"""\b(?:src|href)\s*=\s*["']((?:https?:)?//[^"']+)""", tag, re.IGNORECASE)
        is_code = tag[:7].lower() == "<script" or re.search(
            r"""\brel\s*=\s*["']?[^"'>]*stylesheet""", tag, re.IGNORECASE
        )
        if address and is_code:
            found[address[1]] = tag
    usage.loaded += [(usage.name(path), address, tag) for address, tag in found.items()]


class Page(html.parser.HTMLParser):
    """What a page loads from other sites, the way a browser reads it: also without quotes, or with a > in a value."""

    def __init__(self) -> None:
        super().__init__()
        self.found: dict[str, str] = {}  # address -> the tag

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(reversed(attrs))  # of two with one name the first counts
        address = (values.get("src") or values.get("href") or "").strip()
        is_code = tag == "script" or (tag == "link" and "stylesheet" in (values.get("rel") or "").lower())
        if is_code and re.match(r"(https?:)?//", address, re.IGNORECASE):
            self.found[address] = self.get_starttag_text() or ""


def read_vendored(path: Path, usage: Usage, _: Table) -> None:
    if path.name != "gradle-wrapper.jar":  # wrapper_risk compares that one with Gradle's own
        usage.vendored.append(usage.name(path))


LICENSE_VERSION = r"(?i)\b(licen[sc]es?|[al]?gpl|mpl|apache|bsd|cc[\w-]*)[\s,:(-]*(version\s*)?v?\d+(\.\d+)?(?!\.?\d)"
OWNER = r"(?i)copyright|\(c\)|©|licen[sc]e|https?://"
OWN_VERSION = r"\bv?\d+\.\d+\.\d+|\bv\d+\.\d+|@version\s+\S*\d|^\W*[A-Za-z][\w. -]{1,40} \d+\.\d+\b"


def read_script(path: Path, usage: Usage, _: Table) -> None:
    with path.open("rb") as file:
        lines = file.read(3000).decode("utf-8", "replace").splitlines()[:30]
    comments = "\n".join(re.findall(r"/\*.*?(?:\*/|\Z)|^\s*//[^\n]*", "\n".join(lines), re.DOTALL | re.MULTILINE))
    comments = re.sub(LICENSE_VERSION, "", comments)  # Apache License, Version 2.0 is no version of the file
    if re.search(OWNER, comments) and re.search(OWN_VERSION, comments, re.MULTILINE):
        usage.perhaps_copied.append(usage.name(path))


def file_digest(path: Path) -> str:
    """Of a text with Unix line ends, so that a checkout on Windows has the same one."""
    data = path.read_bytes()
    return hashlib.sha256(data if b"\0" in data else data.replace(b"\r\n", b"\n")).hexdigest()


def pin_problem(root: Path, file: str, terms: Table) -> str:
    """Why a file isn't what was approved, or nothing when it is."""
    path = root / file
    if not path.is_file():
        return f"{file} is gone. Pin the new place, or --drop it"
    if "sha256" in terms:
        return "" if file_digest(path) == terms["sha256"] else f"{file} has changed since it was approved"
    if terms.get("text") and terms["text"] in path.read_text(encoding="utf-8", errors="replace"):
        return ""
    return f"{file} no longer has {terms.get('text') or 'anything to look for'}"


def judge_pins(usage: Usage, decisions: dict[str, Table]) -> list[tuple[int, str]]:
    """What the approved decisions pin must be so, and what the project loads or has copied must be pinned by one."""
    pinned = [
        (key, file, terms)
        for key, decision in decisions.items()
        if decision.get("status") == "approved"
        for file, terms in decision.get("pinned", {}).items()
    ]
    problems = [(key, pin_problem(usage.root, file, terms)) for key, file, terms in pinned]
    findings = [(NO, f"{key}: {problem}") for key, problem in problems if problem]
    for key, file, terms in pinned:
        verdict, why = approval(decisions[key], terms["version"], file) if terms.get("version") else (OK, "")
        findings += [(verdict, f"{key}: {file} holds {terms['version']}. {why}")] if verdict else []
    findings += [
        (NO, f"{file} loads {address}: no approved decision pins it there")
        for file, address, tag in usage.loaded
        if not any(
            file == where and ("sha256" in terms or terms.get("text", "\0") in tag) for _, where, terms in pinned
        )
    ]
    whole = {file for _, file, terms in pinned if "sha256" in terms}
    return findings + [
        (NO, f"{file} is somebody else's file: no approved decision pins it")
        for file in usage.vendored
        if file not in whole
    ]


def pinned_versions(terms: Table, specs: list[str]) -> set[str]:
    """Which version a pinned file holds: as the pin says, or its text, or the decision when that has only one."""
    if terms.get("version"):
        return {terms["version"]}
    if "text" not in terms:
        exact = [spec for spec in specs if not re.match(r"[\[(~^<>=!]", spec)]
        named = [spec for spec in exact if number(spec)] if len(exact) > 1 else exact  # not the commit beside it
        return set(named) if len(named) == 1 and len(exact) == len(specs) else set()
    around = r"(?<![\w.])v?{}(?![\w-]|\.\d)"
    found = {spec for spec in specs if re.search(around.format(re.escape(spec)), terms["text"])}
    if not found:
        written_there = re.findall(r"(?<![\w.])v?(\d+(?:\.\d+)+(?:[-+]\w[\w.]*)?)", terms["text"])
        found = {each for each in written_there if any(in_range(each, spec) for spec in specs)}
    return {each for each in found if number(each)} or found


def pinned_releases(
    usage: Usage, decisions: dict[str, Table], places: Collection[str], releases: Collection[Keyed]
) -> set[Keyed]:
    """The versions of copied files, and of what else a decision ties to a file: no lock file names those."""
    found, used = set(), {key for key, _ in releases}
    for key, decision in decisions.items():
        for file, terms in decision.get("pinned", {}).items():
            if places and not is_in(file, places):
                continue
            versions = pinned_versions(terms, decision.get("versions", []))
            if not versions and ("sha256" in terms or key not in used):
                usage.notes.append(
                    f"{file}: nothing says which version of {written(key)} it has: pin it with --version"
                )
            for version in versions:
                found.add((key, version))
                usage.places.setdefault((key, version), set()).add(file)
    return found


def rename_pinned(release: Keyed, usage: Usage, facts: Table, taken: Collection[Keyed], config: Table) -> Keyed:
    """What to ask about a pinned release: the package that generic:chart.js is published as, if its facts name one."""
    key, version = release
    asked = asked_as(key, facts), version
    if asked == release or is_private(key, config):
        return release
    usage.places.setdefault(asked, set()).update(usage.places.pop(release))
    if asked not in taken:
        usage.decided_as[asked] = key
    return asked


def pinned_places(project: Path, config: Table, decisions: dict[str, Table], key: str, version: str) -> set[str]:
    """Where a copied version is used, for what is accepted only there. Empty when it may also be used somewhere else."""
    decision = decisions.get(key, {})
    if not decision.get("pinned") or not any("in" in terms for terms in decision.get("accepted", {}).values()):
        return set()
    usage = read_usage(project, config)
    is_gradle = any(re.search(GRADLE_FILE, each.source) for each in usage.declared)
    if usage.notes or (is_gradle and key.startswith("maven/")):
        return set()
    pinned_releases(usage, {key: decision}, (), releases_in_use(usage, set()))
    unknown = any(key in note or written(key) in note for note in usage.notes)
    return set() if unknown else usage.places.get((key, version), set())


# --- What else may be a copy: only mentioned, since only a person can tell

ADDRESS_OR_HASH = r"//[\w-]+\.\S|\bsha\d{3}[-:]|\b[0-9a-f]{40}"


def perhaps_copied(usage: Usage, decisions: dict[str, Table]) -> Iterator[str]:
    pinned = {file for decision in decisions.values() for file in decision.get("pinned", {})}
    for file in usage.perhaps_copied:
        if file not in pinned:
            yield f"{file} may be somebody else's: its first lines name a version and an owner. Pin it, or name it in audit_ignore"


def pinned_elsewhere(usage: Usage, decisions: dict[str, Table], config: Table) -> Iterator[str]:
    """Other files with the content or the address that a decision ties to one file."""
    pins = [(key, *each) for key, decision in decisions.items() for each in decision.get("pinned", {}).items()]
    texts = {terms["text"]: key for key, _, terms in pins if re.search(ADDRESS_OR_HASH, terms.get("text", ""))}
    contents = {terms["sha256"]: key for key, _, terms in pins if "sha256" in terms}
    suffixes = {Path(file).suffix for _, file, terms in pins if "sha256" in terms}
    known = {file for _, file, _ in pins}.union(usage.vendored, (file for file, _, _ in usage.loaded))  # judged already
    for file in project_files(usage.root, config["audit_ignore"]) if texts or contents else ():
        path = usage.root / file
        is_like = path.suffix in suffixes
        if file in known or path.suffix == ".md" or re.search(r"[.-]lock\b", file) or not (texts or is_like):
            continue
        try:
            if path.stat().st_size > 5_000_000:
                continue
            key = contents.get(file_digest(path)) if is_like else None
            text = path.read_text(encoding="utf-8", errors="replace") if texts and not key else ""
        except OSError:
            continue  # whoever has to read it says so
        if key:
            yield f"{file} is the same as a file that {key} pins, and isn't pinned itself"
        for each in texts:
            if each in text:
                yield f"{file} also has {each[:100]}, which {texts[each]} pins elsewhere, and isn't pinned itself"


def read_unsupported(path: Path, usage: Usage, _: Table) -> None:
    if path.name not in ("setup.py", "setup.cfg") or re.search(r"(install|setup|extras)_requires?", read(path)):
        usage.notes.append(
            f"{usage.name(path)}: depbook can't read this kind of file. Check it by hand, then name it in audit_ignore"
        )


# npm


def read_package_json(path: Path, usage: Usage, _: Table) -> None:
    data = json.loads(read(path))
    if data.get("name"):
        usage.own.add(usage.key("npm", data["name"], path))
    for group in ("dependencies", "devDependencies", "optionalDependencies"):
        for name, spec in data.get(group, {}).items():
            if re.match(r"(workspace|file|link|portal):", spec):
                continue
            alias = re.fullmatch(r"npm:(@?[^@]+)(?:@(.*))?", spec)
            if alias:
                name, spec = alias[1], alias[2]
            usage.declare("npm", name, None if spec and spec.startswith("catalog:") else spec, path)
    pnpm = data.get("pnpm") or {}
    for table in (data.get("overrides"), data.get("resolutions"), pnpm.get("overrides")):
        for name, spec in overrides_in(table or {}):
            usage.declare("npm", name, spec, path)


def read_pnpm_workspace(path: Path, usage: Usage, _: Table) -> None:
    """Its overrides, where newer pnpm keeps them. One per line, as in pnpm's lock file."""
    section = re.search(r"^overrides:[^\n]*\n((?:[ \t]+[^\n]*\n|\s*\n|#[^\n]*\n)*)", read(path) + "\n", re.MULTILINE)
    for line in section[1].splitlines() if section else []:
        if not line.strip() or line.strip().startswith("#"):
            continue
        match = re.fullmatch(r"""\s+(['"]?)(.+?)\1:\s+(['"]?)([^'"#]+?)\3\s*(?:#.*)?""", line)
        if not match:
            usage.notes.append(f"{usage.name(path)}: can't read the override {line.strip()}")
            continue
        for name, spec in overrides_in({match[2]: match[4]}):
            usage.declare("npm", name, spec, path)


def note_other_sources(path: Path, usage: Usage, config: Table, found: Iterable[tuple[str, str | None, str]]) -> None:
    """[(name, version, address)]. A lock file can take a package from anywhere, which may be somebody's change to it, and
    the registry's advisories say nothing about such a package."""
    for name, version, address in found:
        base = next((url for url in config["npm_urls"] if address.startswith(f"{url.rstrip('/')}/")), None)
        inside = urllib.parse.unquote(address[len(base) :]).strip("/") if base else ""
        if is_private(f"npm/{name}", config) or inside.startswith(f"{name}/-/"):
            continue
        host, key = urllib.parse.urlsplit(address).netloc.rpartition("@")[2] or address, usage.key("npm", name, path)
        if key:  # else it is noted as unreadable
            usage.foreign.append(Foreign(key, version or "", host, usage.name(path)))


def judge_foreign(usage: Usage, decisions: dict[str, Table]) -> tuple[list[Table], list[str]]:
    """What comes from elsewhere, for --json, and a text on what nobody accepted, by file and host. An acceptance names
    the host, as the next change may point to another one."""
    found, open_ones = [], {}
    for each in dict.fromkeys(usage.foreign):
        decision = decisions.get(decided_in(decisions, each.key), {})
        terms = decision.get("accepted", {}).get(f"foreign:{each.host}")
        is_accepted = bool(terms) and not why_lapsed(terms, each.version, [each.file])
        found.append(
            {"package": written(each.key), "version": each.version, "host": each.host, "file": each.file}
            | {"accepted": terms if is_accepted else None}
        )
        if not is_accepted:
            open_ones.setdefault((each.file, each.host), []).append(written(each.key))
    texts = [
        f"{file}: not the registry's package, but from {host}: {', '.join(names[:5])}"
        f"{f' and {len(names) - 5} more' if len(names) > 5 else ''}"
        for (file, host), names in open_ones.items()
    ]
    return found, texts


def overrides_in(table: Table, parent: str = "") -> Iterator[tuple[str, str]]:
    """The versions a project forces on what others bring: npm nests them, yarn writes a/b, pnpm a>b."""
    for selector, value in table.items():
        last = re.split(r"(?<=\w)>(?=[@\w])", selector)[-1]
        match = re.search(r"((?:@[^@/]+/)?[^@/]+)(?:@[^/]*)?$", last)
        name = parent if selector == "." else match[1] if match else last
        if isinstance(value, dict):
            yield from overrides_in(value, name)
            continue
        alias = re.fullmatch(r"npm:(@?[^@]+)@(.+)", value)
        if alias:
            name, value = alias[1], alias[2]
        if value not in ("", "-") and not re.match(
            r"\$|(workspace|file|link|portal|catalog):", value
        ):  # $a: as declared
            yield name, value


def read_package_lock(path: Path, usage: Usage, config: Table) -> None:
    data = json.loads(read(path))
    if "packages" in data:
        resolved = [
            (item.get("name") or where.rpartition("node_modules/")[2], item.get("version"), item["resolved"])
            for where, item in data["packages"].items()
            if "node_modules/" in where and not item.get("link") and "://" in (item.get("resolved") or "")
        ]
        note_other_sources(path, usage, config, resolved)
        usage.lock(
            "npm",
            path,
            [
                (item.get("name") or where.rpartition("node_modules/")[2], item.get("version"))
                for where, item in data["packages"].items()
                if "node_modules/" in where and not item.get("link")
            ],
        )
        return
    found, resolved, waiting = [], [], [data.get("dependencies", {})]
    while waiting:  # version 1 nests them
        for name, item in waiting.pop().items():
            alias = re.fullmatch(r"npm:(@?[^@]+)@(.+)", item["version"])
            found.append((alias[1], alias[2]) if alias else (name, item["version"]))
            resolved += [(*found[-1], item["resolved"])] if "://" in (item.get("resolved") or "") else []
            waiting.append(item.get("dependencies", {}))
    note_other_sources(path, usage, config, resolved)
    usage.lock("npm", path, found)


def read_yarn_lock(path: Path, usage: Usage, config: Table) -> None:
    found, resolved = [], []
    for block in re.split(r"\n\s*\n", read(path)):
        head = re.search(r'^"?(@?[^@\s"#]+)@(?:npm:(@?[^@\s",]+)@)?.*:$', block, re.MULTILINE)
        version = re.search(r'^  version:? "?([^"\n]+)"?$', block, re.MULTILINE)
        resolution = re.search(r'^  resolution: "(@?[^@"]+)@npm:', block, re.MULTILINE)  # yarn 2 and later
        if head and version and not version[1].endswith("-use.local"):
            found.append((resolution[1] if resolution else head[2] or head[1], version[1]))
            address = re.search(
                r'^  (?:resolved "|resolution: "[^"]*?@)((?:git|https?)[^"]*://[^"]+)"', block, re.MULTILINE
            )
            resolved += [(*found[-1], address[1])] if address else []
    note_other_sources(path, usage, config, resolved)
    usage.lock("npm", path, found)


def read_pnpm_lock(path: Path, usage: Usage, config: Table) -> None:
    """Python has no YAML reader, but pnpm writes one package per line."""
    section = re.search(r"^packages:\n(.*?)(?=^\S|\Z)", read(path), re.MULTILINE | re.DOTALL)
    found = []
    for line in re.findall(r"^  (\S.*):$", section[1] if section else "", re.MULTILINE):
        match = re.match(r"'?/?((?:@[^/@]+/)?[^/@]+)[@/](\d[^(_':]*)", line)
        elsewhere = re.match(r"'?((?:@[^/@]+/)?[^/@]+)@([\w+.-]+://[^'(]+)", line)
        if match:
            found.append((match[1], match[2]))
        elif elsewhere and not elsewhere[2].startswith("file:"):
            note_other_sources(path, usage, config, [(elsewhere[1], "", elsewhere[2])])
        elif "@file:" not in line and "@link:" not in line:
            usage.notes.append(f"{usage.name(path)}: not from the registry: {line}")
    usage.lock("npm", path, found)


# Python


def declare_requirement(text: str, path: Path, usage: Usage) -> None:
    match = re.match(r"([A-Za-z0-9][\w.-]*)\s*(?:\[[^]]*])?\s*(?:@\s*(\S+)|\(?([^;)]*)\)?)", text.strip())
    if not match:
        usage.notes.append(f"{usage.name(path)}: can't read {text.strip()}")
        return
    usage.declare("pypi", match[1], match[2] or match[3], path)


def read_pyproject(path: Path, usage: Usage, _: Table) -> None:
    data = load_toml(path)
    meta, tool = data.get("project", {}), data.get("tool", {})
    poetry = tool.get("poetry", {})
    for name in filter(None, (meta.get("name"), poetry.get("name"))):
        usage.own.add(usage.key("pypi", name, path))
    for name, source in tool.get("uv", {}).get("sources", {}).items():
        if isinstance(source, dict) and (source.get("workspace") or "path" in source):
            usage.own.add(usage.key("pypi", name, path))
        elif isinstance(source, dict) and source.keys() & {"git", "url"}:
            usage.declare("pypi", name, source.get("git") or source["url"], path)
    groups = [
        meta.get("dependencies", []),
        data.get("build-system", {}).get("requires", []),
        *meta.get("optional-dependencies", {}).values(),
        *data.get("dependency-groups", {}).values(),
    ]
    for text in (text for group in groups for text in group if isinstance(text, str)):  # a table includes a group
        declare_requirement(text, path, usage)
    tables = [
        poetry.get("dependencies", {}),
        poetry.get("dev-dependencies", {}),
        *(group.get("dependencies", {}) for group in poetry.get("group", {}).values()),
    ]
    for name, value in (item for table in tables for item in table.items()):
        for each in value if isinstance(value, list) else [value]:
            facts = each if isinstance(each, dict) else {"version": each}
            if name.lower() != "python" and "path" not in facts:
                spec = facts.get("git") or facts.get("url") or facts.get("version")
                usage.declare("pypi", name, None if spec == "*" else spec, path)


def read_requirements(path: Path, usage: Usage, config: Table, seen: tuple[Path, ...] = ()) -> None:
    text = re.sub(r"\\\n", " ", read(path))
    lines = [re.sub(r"(^|\s)#.*", "", line).strip() for line in text.splitlines()]
    pinned, hashed = [], []
    is_compiled = path.suffix == ".txt" and path.with_suffix(".in").exists()  # pip-compile's: a lock file
    for line in filter(None, lines):
        included = re.match(r"(?:-r|-c|--requirement|--constraint)[\s=]*(\S+)", line)
        if included:
            other = (path.parent / included[1]).resolve()
            if not other.is_relative_to(usage.root) or not other.is_file():
                usage.notes.append(f"{usage.name(path)}: can't read {included[1]}")
            elif not re.fullmatch(REQUIREMENTS, usage.name(other)) and other not in seen:  # else it is read anyway
                read_requirements(other, usage, config, (*seen, other))
            continue
        editable = re.match(r"(?:-e|--editable)[\s=]*(\S+)", line)
        if editable or re.match(r"\.{0,2}/|\.$|[\w+]+://", line):
            address = editable[1] if editable else line
            if "://" in address:
                usage.notes.append(f"{usage.name(path)}: not from the registry: {address}")
            continue
        if line.startswith("-"):
            continue
        requirement = re.split(r"\s--", line)[0]
        exact = re.match(r"([\w.-]+)\s*(?:\[[^]]*])?\s*==\s*([^\s;,*]+)\s*(?:;|$)", requirement)
        pinned.append(exact and (exact[1], exact[2]))
        hashed.append("--hash" in line)
        if not is_compiled:
            declare_requirement(requirement, path, usage)
    # With hashes pip refuses whatever the file doesn't list, so the list is complete
    if pinned and all(pinned) and (is_compiled or all(hashed)):
        usage.lock("pypi", path, pinned)


def read_python_lock(path: Path, usage: Usage, _: Table) -> None:
    data = load_toml(path)
    found = []
    for item in data.get("package", []) + data.get("packages", []):  # packages in pylock.toml
        source = item.get("source", {})
        is_local = source.keys() & {"editable", "virtual", "directory", "path"} or source.get("type") == "directory"
        if not is_local and "directory" not in item and "path" not in item:
            found.append((item["name"], item.get("version")))
    usage.lock("pypi", path, found)


# GitHub Actions


def read_workflow(path: Path, usage: Usage, _: Table) -> None:
    # Also in one line: - { uses: owner/action@commit }
    uses = r"""(?:^|[{,])\s*(?:-\s*)?["']?uses["']?\s*:\s*["']?([^\s"'#,}]+)["']?[ \t},\]]*(?:#[ \t]*(\S+))?"""
    for target, label in re.findall(uses, read(path), re.MULTILINE):
        if target.startswith("./"):
            continue
        if target.startswith("docker://"):
            declare_image(target.removeprefix("docker://"), path, usage)
            continue
        name, at, ref = target.partition("@")
        if "://" in target or not at or "/" not in name:
            usage.notes.append(f"{usage.name(path)}: can't read uses: {target}")
            continue
        usage.declare("github", "/".join(name.split("/")[:2]), ref, path, label)


# Gradle. The files are read first: running Gradle runs its plugins, so they must be approved by then

GRADLE_PLUGINS = {
    "org.jetbrains.kotlin.jvm": "org.jetbrains.kotlin:kotlin-gradle-plugin",
    "org.jetbrains.kotlin.android": "org.jetbrains.kotlin:kotlin-gradle-plugin",
    "org.jetbrains.kotlin.multiplatform": "org.jetbrains.kotlin:kotlin-gradle-plugin",
    "org.jetbrains.kotlin.plugin.serialization": "org.jetbrains.kotlin:kotlin-serialization",
    "org.jetbrains.kotlin.plugin.spring": "org.jetbrains.kotlin:kotlin-allopen",
    "org.jetbrains.kotlin.plugin.jpa": "org.jetbrains.kotlin:kotlin-noarg",
}


def plugin_module(identifier: str, config: Table) -> str:
    known = GRADLE_PLUGINS | config["gradle_plugins"]
    return known.get(identifier, f"{identifier}:{identifier}.gradle.plugin")


def read_gradle(path: Path, usage: Usage, config: Table) -> None:
    text = re.sub(
        r"""("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|//[^\n]*|/\*.*?\*/""",  # comments, not the // in a URL
        lambda match: match[1] or " ",
        read(path),
        flags=re.DOTALL,
    )
    setting = r"""\b(\w+[vV]ersion)\s*(?:=|\.set\s*\(|\()?\s*["'](\d+\.[^"'$\n]*)["']"""  # 17 is Java's
    usage.settings += [(usage.name(path), name, version) for name, version in re.findall(setting, text)]
    usage.referenced |= {*re.findall(r"\b\w+[vV]ersion\b", re.sub(setting, " ", text))}
    known = gradle_constants(path, usage.root, text)

    def declare(name: str, spec: str | None) -> None:
        name, spec = (
            re.sub(r"\$\{?(\w+)}?", lambda match: known.get(match[1], match[0]), each or "") for each in (name, spec)
        )
        if "$" in name + spec:
            usage.gradle_blocked.append(f"{usage.name(path)}: can't read {name}{':' if spec else ''}{spec}")
        else:
            usage.declare("maven", name, spec, path)

    quoted = r"""["']([^"'\n]+)["']"""
    version_part = rf"""\s*\.?\s*version\s*\(?\s*(?:{quoted}|(\w+))"""
    for identifier, version, variable in re.findall(rf"\bid\s*\(?\s*{quoted}\s*\)?{version_part}", text):
        declare(plugin_module(identifier, config), version or f"${variable}")
    for name, version, variable in re.findall(rf"\bkotlin\s*\(\s*{quoted}\s*\){version_part}", text):
        declare(plugin_module(f"org.jetbrains.kotlin.{name}", config), version or f"${variable}")
    for address in re.findall(r"""\bapply\s*\(?\s*from\s*[:=]\s*["'](https?:[^"']+)""", text):
        usage.gradle_risks.append(f"{usage.name(path)}: runs a script from {address}")

    part = r"[\w.${}-]+"
    blocks = list(gradle_blocks(text, "dependencies"))
    for block in blocks:
        for name, version in re.findall(rf"""["']({part}:{part})(?::([^"':@\n]+))?(?:[:@][^"'\n]*)?["']""", block):
            declare(name, version)
        in_parts = rf"\bgroup\s*[:=]\s*{quoted}\s*,\s*name\s*[:=]\s*{quoted}(?:\s*,\s*version\s*[:=]\s*{quoted})?"
        for group, name, version in re.findall(in_parts, block):
            declare(f"{group}:{name}", version)
        for name, version in re.findall(rf"(?<![\w.])kotlin\s*\(\s*{quoted}\s*(?:,\s*{quoted}\s*)?\)", block):
            declare(f"org.jetbrains.kotlin:kotlin-{name}", version)
    # Elsewhere, such as force(...), only what has a version: "app:sub:task" is a task
    rest = functools.reduce(lambda left, block: left.replace(block, ""), blocks, text)
    for name, version in re.findall(rf"""["']({part}:{part}):(\d[^"':@\n]*|\$[^"':@\n]+)["']""", rest):
        declare(name, version)


def gradle_constants(path: Path, root: Path, text: str) -> dict[str, str]:
    """Names a version may be written as: gradle.properties, and plain strings in the file itself."""
    known = {}
    folders = [folder for folder in path.parents if folder.is_relative_to(root)]
    for folder in reversed(folders):
        if (folder / "gradle.properties").is_file():
            known |= re.findall(r"^\s*([\w.]+)\s*[=:]\s*(\S+)\s*$", read(folder / "gradle.properties"), re.MULTILINE)
    return known | dict(re.findall(r"""\b(\w+)\s*=\s*["']([^"'$\n]+)["']""", text))


def gradle_blocks(text: str, name: str) -> Iterator[str]:
    for start in re.finditer(rf"\b{name}\s*\{{", text):
        depth, end = 1, start.end()
        while depth and end < len(text):
            depth += {"{": 1, "}": -1}.get(text[end], 0)
            end += 1
        yield text[start.end() : end]


def read_version_catalog(path: Path, usage: Usage, config: Table) -> None:
    data = load_toml(path)

    def version_of(value: typing.Any) -> str | None:
        if isinstance(value, dict) and "ref" in value:
            value = data["versions"][value["ref"]]
        if isinstance(value, dict):
            value = value.get("strictly") or value.get("require") or value.get("prefer")
        return value

    for item in data.get("libraries", {}).values():
        if isinstance(item, str):
            group, name, version = (item.split(":") + [None])[:3]
            usage.declare("maven", f"{group}:{name}", version, path)
        else:
            usage.declare(
                "maven", item.get("module") or f"{item['group']}:{item['name']}", version_of(item.get("version")), path
            )
    for item in data.get("plugins", {}).values():
        if isinstance(item, str):
            identifier, _, version = item.partition(":")
        else:
            identifier, version = item["id"], version_of(item.get("version"))
        if version:  # else it is Gradle's own, or comes from the build itself
            usage.declare("maven", plugin_module(identifier, config), version, path)


def read_gradle_lock(path: Path, usage: Usage, _: Table) -> None:
    usage.lock("maven", path, re.findall(r"^([^#:=\s]+:[^:=\s]+):([^=\s]+)=", read(path), re.MULTILINE))


def read_gradle_wrapper(path: Path, usage: Usage, _: Table) -> None:
    line = re.search(r"^\s*distributionUrl\s*=\s*(\S+)", read(path), re.MULTILINE)
    if not line:
        raise DepbookError("no distributionUrl")
    address = line[1].replace("\\", "")
    official = re.fullmatch(r"https://services\.gradle\.org/distributions/gradle-(.+)-(?:bin|all)\.zip", address)
    usage.declare("generic", "gradle", official[1] if official else address, path)
    if not re.search(r"^\s*distributionSha256Sum\s*=\s*[0-9a-f]{64}\s*$", read(path), re.MULTILINE):
        usage.gradle_risks.append(
            f"{usage.name(path)}: no distributionSha256Sum, so nobody checks the Gradle it downloads"
        )


REQUIREMENTS = r"(.*/)?([\w.-]*requirements[\w.-]*|requirements/[\w.-]+)\.(txt|in)"
READERS = [
    (r"(.*/)?pnpm-workspace\.yaml", read_pnpm_workspace),
    (r"(.*/)?package\.json", read_package_json),
    (r"(.*/)?(package-lock|npm-shrinkwrap)\.json", read_package_lock),
    (r"(.*/)?yarn\.lock", read_yarn_lock),
    (r"(.*/)?pnpm-lock\.yaml", read_pnpm_lock),
    (r"(.*/)?pyproject\.toml", read_pyproject),
    (REQUIREMENTS, read_requirements),
    (r"(.*/)?((uv|poetry|pdm)\.lock|pylock(\.[\w-]+)?\.toml)", read_python_lock),
    (r"\.github/workflows/[^/]+\.ya?ml|(.*/)?action\.ya?ml", read_workflow),
    (r"(.*/)?[^/]+\.gradle(\.kts)?", read_gradle),
    (r"(.*/)?[^/]+\.versions\.toml", read_version_catalog),
    (r"(.*/)?[\w-]*gradle\.lockfile", read_gradle_lock),
    (r"(.*/)?gradle/wrapper/gradle-wrapper\.properties", read_gradle_wrapper),
    (r"(.*/)?(Pipfile|setup\.py|setup\.cfg|pom\.xml|bun\.lockb?)", read_unsupported),
    (r"(.*/)?(([\w.-]+\.)?(Docker|Container)file|(Docker|Container)file[.-][\w.-]+)", read_dockerfile),
    (r".*\.(html?|gsp|jsp|ftlh?|hbs|mustache|twig|erb|ejs|php|cshtml|jinja2?|j2|vue|svelte)", read_page),
    (r".*\.(min\.(js|mjs|css)|jar)", read_vendored),
    (r".*\.(js|mjs|cjs|css)", read_script),
]
GRADLE_FILE = r"\.gradle(\.kts)?$|\.versions\.toml$"

# Added to the build from outside, so nothing in the project changes. It asks for metadata only, not jars.
# Writes to a file: the daemon may outlive us and keep our pipes open
GRADLE_SCRIPT = """
def out = new File('%s')
def say = { Object... parts -> out.append(parts.join('\\t') + '\\n', 'UTF-8') }
def list = { kind, configurations, folder ->
    configurations.findAll { it.canBeResolved }.each { configuration ->
        def result = configuration.incoming.resolutionResult
        result.allComponents.each {
            if (it.id instanceof org.gradle.api.artifacts.component.ModuleComponentIdentifier)
                say(kind, it.id.group + ':' + it.id.module, it.id.version, folder.canonicalPath, configuration.name)
        }
        if (kind == 'library' && configuration.name.endsWith('untimeClasspath'))
            say('classpath', configuration.name, '', folder.canonicalPath)
        result.allDependencies.each {
            if (it instanceof org.gradle.api.artifacts.result.UnresolvedDependencyResult)
                say('unresolved', it.attempted, configuration.name, folder.canonicalPath, kind)
        }
        if (kind == 'library') result.root.dependencies.each {
            if (it.requested instanceof org.gradle.api.artifacts.component.ModuleComponentSelector)
                say('direct', it.requested.group + ':' + it.requested.module, '')
        }
    }
}
gradle.settingsEvaluated { list('plugin', it.buildscript.configurations, it.settingsDir) }
gradle.projectsEvaluated { build ->
    say('build', build.rootProject.projectDir.canonicalPath, '')
    build.rootProject.allprojects { project ->  // not each: only this locks the project, as resolving needs
        list('plugin', project.buildscript.configurations, project.projectDir)
        list('library', project.configurations, project.projectDir)
    }
}
"""


# What a build needs from the environment. The rest stays here: in CI it holds tokens, and the build's code could send them
GRADLE_ENV = (
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "TEMP",
    "TMP",
    "TMPDIR",
    "HOME",
    "HOMEDRIVE",
    "HOMEPATH",
    "USERPROFILE",
    "USER",
    "USERNAME",
    "LOGNAME",
    "APPDATA",
    "LOCALAPPDATA",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "LANG",
    "LC_ALL",
    "JAVA_HOME",
    "GRADLE_USER_HOME",
    "ANDROID_HOME",
    "ANDROID_SDK_ROOT",
    "CI",
)


def gradle_environment(extra: Iterable[str]) -> dict[str, str]:
    return {name: value for name, value in os.environ.items() if name.upper() in (*GRADLE_ENV, *map(str.upper, extra))}


def wrapper_risk(folder: Path, version: str) -> str | None:
    """gradle-wrapper.jar runs before anything else, and no reviewer can read it. Is it the one Gradle published?"""
    jar = folder / "gradle/wrapper/gradle-wrapper.jar"
    if not jar.is_file():
        return f"{jar} is missing"
    try:
        expected = fetch(f"https://services.gradle.org/distributions/gradle-{version}-wrapper.jar.sha256", text=True)[0]
    except (OSError, ValueError) as error:
        return f"nobody could check gradle-wrapper.jar: no answer from services.gradle.org ({error})"
    if hashlib.sha256(jar.read_bytes()).hexdigest() == expected.strip():
        return None
    return (
        f"{jar} is not the one of Gradle {version}. An older one is harmless, a changed one is not: "
        f"get it anew with gradlew wrapper --gradle-version {version}, and look at the diff"
    )


def run_gradle(folder: Path, offline: bool, extra: Iterable[str] = ()) -> list[tuple[str, ...]]:
    """[(kind, name, version)] from Gradle itself, by the build's own wrapper. A version comes with its project's folder."""
    is_windows = os.name == "nt"
    wrapper = folder / ("gradlew.bat" if is_windows else "gradlew")
    if not wrapper.is_file():
        raise DepbookError(f"{wrapper} is missing")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
        script, out, log = (Path(temporary).resolve() / name for name in ("depbook.gradle", "out", "log"))
        out.touch()
        write(script, GRADLE_SCRIPT % out.as_posix().replace("'", "\\'"))
        # No daemon: nothing of the build stays behind. Strict: a checksum the project keeps can't be waved through
        command = [
            *([] if is_windows else ["sh"]),
            str(wrapper),
            "--quiet",
            "--no-daemon",
            "--no-configuration-cache",
            "--dependency-verification",
            "strict",
            "--no-configure-on-demand",
            "-Dorg.gradle.unsafe.isolated-projects=false",
            "--init-script",
            str(script),
            *(["--offline"] if offline else []),
            "help",
        ]
        with log.open("wb") as output:
            code = subprocess.run(
                command,
                cwd=folder,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                env=gradle_environment(extra),
            ).returncode
        if code:
            text = log.read_text(encoding="utf-8", errors="replace").strip()
            raise DepbookError(f"Gradle failed in {folder}:\n{text[-2000:]}")
        return sorted({tuple(line.split("\t")) for line in read(out).splitlines()})


def gradle_folders(usage: Usage) -> list[Path]:
    return [(usage.root / each.source).parents[2] for each in usage.declared if each.key == "generic/gradle"]


def resolve_gradle(usage: Usage, offline: bool, config: Table) -> None:
    """Adds what Gradle resolves: versions from BOMs, those a conflict raised, and all that comes with them."""
    usage.locks = [lock for lock in usage.locks if lock[0] != "maven"]  # Gradle has read those itself
    usage.places = {release: places for release, places in usage.places.items() if not release[0].startswith("maven/")}
    seen = set()
    for folder in gradle_folders(usage):
        if folder.resolve() in seen:  # part of a build that already ran
            continue
        try:
            found = run_gradle(folder, offline, config["gradle_env"])
        except (DepbookError, OSError) as error:
            usage.notes.append(str(error))
            usage.runtime_gaps[f"Gradle failed in {usage.name(folder)}"] = None
            continue
        usage.gradle_ran = True
        read_runtime(found, folder, usage, config)
        seen |= {Path(name).resolve() for kind, name, *_ in found if kind == "build"}
        projects = {}
        for kind, name, version, *where in found:
            if kind in ("plugin", "library"):
                projects.setdefault(where[0] if where else str(folder), {})[name, version] = None  # each once
        for where, releases in projects.items():
            inside = Path(where).resolve()
            place = inside.relative_to(usage.root).as_posix() if inside.is_relative_to(usage.root) else where
            usage.lock("maven", folder / "gradlew", releases, place)  # any file may declare it, so they stay together
            usage.builds.append({"folder": usage.name(folder), "place": place, "releases": [*releases]})
        usage.added |= {usage.key("maven", name, folder / "gradlew") for kind, name, *_ in found if kind == "direct"}
        lost = {}
        for kind, name, configuration, *where in found:
            if kind != "unresolved":
                continue
            text = f"Gradle couldn't resolve {name} ({configuration})"
            if configuration not in config["gradle_gaps"] or "plugin" in where:
                lost[text] = None
            elif ships(configuration, where[0] if where else str(folder), usage, config) is False:
                usage.accepted_gaps[text] = None
            else:
                lost[f"{text}. It may get into the product: gradle_gaps takes it once gradle_build names it too"] = None
        usage.notes += lost  # once for all the projects that miss it
    for source in sorted({each.source for each in usage.declared if re.search(GRADLE_FILE, each.source)}):
        if not any((usage.root / source).resolve().is_relative_to(folder) for folder in seen):
            usage.notes.append(f"{source}: no Gradle run covered it")
            usage.runtime_gaps[f"no Gradle run covered {source}"] = None


# Configurations that Gradle's own plugins and other common ones fill, and that nobody ships. What a runtimeClasspath
# has as well counts there. Any other may be copied into the product, as an application server or an agent is, so those
# are for a person to sort. So is a name that a project could have given to something else, such as Grails' "console"
BUILD_CONFIGURATIONS = (
    r"(.*C|c)ompileClasspath|(.*A|a)nnotationProcessor|kotlin[A-Z]\w*|checkstyle|pmd|pmdAux|codenarc|jacocoA(gent|nt)"
    r"|(.*[a-z])DependenciesMetadata|kapt([A-Z]\w*)?|kover[A-Z]\w*|developmentOnly|gspCompile"
)


TEST_CONFIGURATION = r"test|.*Test"


def ships(configuration: str, where: str, usage: Usage, config: Table) -> bool | None:
    """Whether what a project's configuration holds gets into the product; None when only a person can say."""
    if configuration in config["gradle_runtime"]:
        return True
    if configuration in config["gradle_build"]:
        return False
    inside = Path(where).resolve()
    parts = inside.relative_to(usage.root).parts if inside.is_relative_to(usage.root) else ()
    if "buildSrc" in parts or re.match(TEST_CONFIGURATION, configuration):
        return False
    if configuration.endswith("untimeClasspath"):
        return True
    return False if re.fullmatch(BUILD_CONFIGURATIONS, configuration) else None


def read_runtime(found: list[tuple[str, ...]], folder: Path, usage: Usage, config: Table) -> None:
    """Sorts what one Gradle run resolved into what ships, what doesn't, and what nobody knows about."""
    if not any(kind == "classpath" and ships(name, where[0], usage, config) for kind, name, _, *where in found):
        # A kind of project that calls it something else
        usage.runtime_gaps[f"Gradle has no runtimeClasspath in {usage.name(folder)}"] = None
    for kind, name, version, *where in found:
        place = where[0] if where else str(folder)
        is_lost = kind == "unresolved" and "plugin" not in where  # without what a plugin lacks, the build fails anyway
        usage.configurations |= {version} if is_lost else set()
        usage.lost_in |= {version} if is_lost else set()
        if is_lost and ships(version, place, usage, config) is not False:
            usage.runtime_gaps[f"Gradle couldn't resolve all of its configuration {version}"] = None
        if kind not in ("plugin", "library"):
            continue
        release = usage.key("maven", name, folder) or "", version
        usage.resolved.add(release)
        configuration = where[1] if len(where) > 1 else ""
        usage.configurations |= {configuration} if kind == "library" else set()
        answer = False if kind == "plugin" else ships(configuration, place, usage, config)
        if answer:
            usage.runtime.add(release)
        if answer is None:
            usage.unsorted.setdefault(release, set()).add(configuration)


def is_runtime(usage: Usage, key: str, version: str) -> bool | None:
    """Whether it gets into the product; None when nobody can say. A lock file's "dev" says too little: what a
    bundler puts into a page often counts as that."""
    if key.startswith("github/"):
        return False
    if (key, version) in usage.runtime:
        return True
    if key.startswith("maven/") and key.endswith(".gradle.plugin"):  # only points to a plugin, and has no code
        return False
    is_sorted = (key, version) in usage.resolved and (key, version) not in usage.unsorted
    return False if is_sorted and not usage.runtime_gaps else None


def runtime_text(usage: Usage, key: str, version: str) -> str:
    """The same for a person, only about libraries."""
    answer = is_runtime(usage, key, version)
    if not key.startswith("maven/") or (key, version) not in usage.resolved:
        return ""
    if answer is not None:
        return "used at runtime" if answer else "not used at runtime"
    names = ", ".join(sorted(usage.unsorted.get((key, version), ())))
    why = [f"in Gradle's configuration {names}"] if names else [*usage.runtime_gaps]
    return f"perhaps used at runtime: {'; '.join(why)}"


def idle_settings(usage: Usage, config: Table) -> list[str]:
    """Names in the settings that do nothing, as a misspelt one."""
    if not usage.gradle_ran or any(reason.startswith("Gradle failed") for reason in usage.runtime_gaps):
        return []
    return [
        f"Gradle has no library in a configuration {name}, which gradle_runtime or gradle_build names"
        for name in config["gradle_runtime"] + config["gradle_build"]
        if name not in usage.configurations
    ] + [
        f"Gradle misses nothing in a configuration {name}, which gradle_gaps names"
        for name in config["gradle_gaps"]
        if name not in usage.lost_in
    ]


# --- Commands on what the project uses


def judge(each: Declared, usage: Usage, decisions: dict[str, Table]) -> list[tuple[int | None, str, str]]:
    """[(verdict, version, why)] on one declared dependency; a None verdict waits for Gradle."""
    decision = decisions.get(decided_in(decisions, each.key), {})
    versions = usage.versions_of(each)
    exact = each.spec if each.spec in decision.get("versions", []) else None
    if versions or exact or decision.get("status") != "approved":
        named = sorted(versions) or [each.spec or "any version"]
        found = [
            (verdict, version, why)
            for version in named
            for place in usage.places_of(each, version)
            for verdict, why in [approval(decision, version, place)]
        ]
        return list(dict.fromkeys(found))
    if each.key.startswith("maven/") and not each.spec and not usage.gradle_ran:
        return [(None, "any version", "Gradle has to say its version")]
    return [(UNSURE, each.spec or "any version", "Can't tell: no lock file says which version it is")]


def look_at_use(project: Path, config: Table, options: argparse.Namespace) -> tuple[Usage, dict[str, Table]]:
    """What the project uses, with Gradle's own answer unless the files name something that isn't approved."""
    usage = read_usage(project, config)
    decisions = load_decisions(project)
    has_wrapper = any(each.key == "generic/gradle" for each in usage.declared)
    if not has_wrapper and any(re.search(GRADLE_FILE, each.source) for each in usage.declared):
        usage.notes.append("no Gradle wrapper, so nobody could ask Gradle for the versions")
    if options.no_gradle or not has_wrapper:
        return usage, decisions
    if not options.offline:
        versions = {each.source: each.spec or "" for each in usage.declared if each.key == "generic/gradle"}
        risks = [
            wrapper_risk((usage.root / source).parents[2], version)
            for source, version in versions.items()
            if not is_address(version)
        ]
        usage.gradle_risks += filter(None, risks)
    blocked = (
        usage.gradle_risks
        + usage.gradle_blocked
        + [
            f"{each.key}@{version}"
            for each in usage.declared
            if each.key.startswith(("maven/", "generic/gradle"))
            for verdict, version, _ in judge(each, usage, decisions)
            if verdict
        ]
    )
    if blocked and not options.run_gradle:
        usage.notes.append(
            "Gradle was not run, since that runs its plugins. First settle: "
            f"{', '.join(dict.fromkeys(blocked))}. To run it anyway: --run-gradle"
        )
        return usage, decisions
    print("Asking Gradle for the versions it resolves", file=sys.stderr)
    resolve_gradle(usage, options.offline, config)
    return usage, decisions


def unread(usage: Usage) -> dict[str, None]:
    return dict.fromkeys(usage.notes + usage.gradle_risks + ([] if usage.gradle_ran else usage.gradle_blocked))


def audit(options: argparse.Namespace) -> int:
    """Compares what the project uses with what it decided. Asks no advisory source."""
    project = find_project()
    config = load_config(project)
    usage, decisions = look_at_use(project, config, options)
    findings, waiting, others = {}, set(), set()  # {(verdict, text): files}
    for each in usage.declared:
        for verdict, version, why in judge(each, usage, decisions):
            if verdict is None:
                waiting.add(each.key)
            elif verdict:
                note = f". It is {text}" if (text := runtime_text(usage, each.key, version)) else ""
                findings.setdefault((verdict, f"{each.key}@{version}: {why}{note}"), []).append(each.source)
        is_commit = re.fullmatch(r"[0-9a-f]{40,64}", each.spec or "")
        if each.key.startswith("github/") and config["pin_actions"] and not is_commit:
            text = f"{each.key}@{each.spec}: Not pinned: a tag or a branch can be moved, a commit can't"
            findings.setdefault((NO, text), []).append(each.source)
        if each.key.startswith("docker/") and config["pin_images"] and not (each.spec or "").startswith("sha256:"):
            text = f"{each.key}@{each.spec}: Not pinned: a tag can be moved, a digest can't"
            findings.setdefault((NO, text), []).append(each.source)
    declared = {each.key for each in usage.declared}
    used = declared.union(*(versions for _, _, versions in usage.locks))
    for (key, version), places in usage.places.items():
        decision = decisions.get(decided_in(decisions, key), {})
        if key in declared and not decision.get("via"):  # its other copies are what other packages asked for
            continue
        if decision.get("status") == "rejected":
            findings[NO, f"{key}: Rejected here, but another package brings it in"] = []
        elif decision.get("status") == "approved":
            for place in sorted(places):
                verdict, why = approval(decision, version, place)
                if verdict and decision.get("via"):  # held here on purpose, so a slip matters
                    finding = (verdict, f"{key}@{version}: {why}. Another package brings it in")
                    findings.setdefault(finding, []).append(place)
                elif verdict:
                    others.add((key, version))
    findings |= {finding: [] for finding in judge_pins(usage, decisions)}
    findings |= {(UNSURE, note): [] for note in unread(usage)}
    foreign, texts = judge_foreign(usage, decisions)
    findings |= {(NO, text): [] for text in texts}
    options.result |= {
        "findings": [
            {"verdict": "no" if verdict == NO else "unsure", "text": text, "files": sorted({*files})}
            for (verdict, text), files in sorted(findings.items())
        ],
        "foreign": foreign,
        "unread": [*unread(usage)],
        "accepted_gaps": [*usage.accepted_gaps],
    }
    for (verdict, text), files in sorted(findings.items()):
        where = f" ({', '.join(dict.fromkeys(files))})" if files else ""
        print(harmless_text(f"{'NO' if verdict == NO else 'UNSURE':<7}{text}{where}"))
    for text in usage.accepted_gaps:
        print(harmless_text(f"Accepted in gradle_gaps: {text}"))
    print(f"{len(declared)} declared, {len(used - declared)} more come with them")
    if waiting:
        print(f"Only Gradle knows the versions of: {', '.join(sorted(waiting))}")
        print("    These were not checked")
    given = given_versions(usage)
    several = {key: versions for key, versions in given.items() if len(versions) > 1}
    for key, versions in several.items():
        told = "; ".join(f"{version} in {', '.join(places)}" for version, places in versions.items())
        print(f"{key} has several versions here: {told}")
    added = {key for key in usage.added if key and decided_in(decisions, key) not in decisions} - declared
    if added:
        print(f"Gradle's plugins add, without a decision here: {', '.join(sorted(added))}")
    complete = {ecosystem for ecosystem, _, _ in usage.locks if ecosystem != "maven" or usage.gradle_ran}
    if others:
        print(
            f"Other packages bring versions outside what is approved here: {', '.join('@'.join(each) for each in sorted(others))}"
        )
    speaking = {decided_in(decisions, key) for key in used}
    unused = [
        key
        for key, decision in decisions.items()
        if key.split("/")[0] in complete
        and key not in speaking
        and not decision.get("pinned")
        and decision.get("status") == "approved"
        and decision.get("scope") == "build"
    ]
    if unused:
        print(f"Approved, but nothing here uses it: {', '.join(unused)}")
    notes = [*outdated(usage, decisions, complete), *unnamed_versions(usage, decisions)]
    notes += [*perhaps_copied(usage, decisions), *pinned_elsewhere(usage, decisions, config)]
    for line in notes:
        print(harmless_text(line))
    options.result |= {
        "waiting": [written(key) for key in sorted(waiting)],
        "versions": {written(key): versions for key, versions in given.items()},
        "added_by_plugins": [written(key) for key in sorted(added)],
        "outside_approval": [written(*each) for each in sorted(others)],
        "unused": [written(key) for key in unused],
        "notes": notes,
    }
    return worst({OK, *(verdict for verdict, _ in findings)})


def given_versions(usage: Usage) -> dict[str, dict[str, list[str]]]:
    """{key: {version: places}} of the libraries whose version a BOM or a conflict decides, as Gradle resolved them."""
    named = sorted({each.key for each in usage.declared if each.key.startswith("maven/") and not each.spec})
    return {
        key: {version: sorted(places) for (other, version), places in sorted(usage.places.items()) if other == key}
        for key in (named if usage.gradle_ran else ())
    }


# Settings that name no package: the language, Java, Gradle itself
NO_PACKAGE = ("languageversion", "apiversion", "javaversion", "jvmversion", "gradleversion")


def unnamed_versions(usage: Usage, decisions: dict[str, Table]) -> Iterator[str]:
    """Versions in Gradle files that may be a build tool's. The name of a setting doesn't tell the package, so it is
    only mentioned: a wrong guess would look checked."""
    known = {(each.source, each.spec) for each in usage.declared}
    pinned = [
        (file, terms.get("text", ""))
        for decision in decisions.values()
        for file, terms in decision.get("pinned", {}).items()
    ]
    for file, name, version in dict.fromkeys(usage.settings):
        is_known = (file, version) in known or any(file == where and version in text for where, text in pinned)
        if not is_known and name not in usage.referenced and name.lower() not in NO_PACKAGE:
            yield f"{file}: {name} = {version}, of an unknown package. If a build tool runs it, name it in versions_in"


def outdated(usage: Usage, decisions: dict[str, Table], complete: set[str]) -> Iterator[str]:
    """What a decision says about the project that isn't so any more. Worth a look, but no reason to fail."""
    sources_of = {}
    for each in usage.declared:
        sources_of.setdefault(each.key, set()).add(each.source)
    for key, decision in decisions.items():
        if key in sources_of and decision.get("status") == "approved" and decision.get("scope") == "tool":
            yield f"{key} has the scope tool, but the project names it in {', '.join(sorted(sources_of[key]))}: scope=build"
    versions = {}
    for key, version in usage.places:
        versions.setdefault(key, set()).add(version)
    for key, decision in decisions.items():
        if decision.get("status") != "approved":
            continue
        for parent in decision.get("via", []):
            other, then = parse_package(parent)
            now = versions.get(other, set())
            if other.split("/")[0] not in complete or (now and then in (None, *now)):
                continue
            state = f"which is now {' and '.join(sorted(now))}" if now else "which nothing uses any more"
            print_name = f"{other}@{then}" if then else other
            yield f"{key} is here because of {print_name}, {state}: is it still needed?"
        last = decision.get("updated", {}).get("to")
        now = versions.get(key, set())
        if last and now and last not in now:
            yield f"{key}: its last recorded update is to {last}, and the project uses {' and '.join(sorted(now))}"


def releases_in_use(usage: Usage, elsewhere: Collection[str]) -> set[Keyed]:
    """Every version the files and Gradle name. elsewhere: the packages whose versions another source gives."""
    releases = {(key, version) for _, _, versions in usage.locks for key, each in versions.items() for version in each}
    locked = set(usage.places)
    for each in usage.declared:
        versions = {each.label} if number(each.label) else usage.versions_of(each)
        if number(each.label) and each.key.startswith("github/") and re.fullmatch(r"[0-9a-f]{40}", each.spec or ""):
            usage.pins.setdefault((each.key, each.label), set()).add(each.spec or "")
        for release in {(each.key, version) for version in versions}:
            releases.add(release)
            if release not in locked:
                usage.places.setdefault(release, set()).add(each.source)
        if not versions and each.key not in elsewhere:
            usage.notes.append(f"{each.key}: nothing says which version is used ({each.source})")
    return releases


def cached_releases() -> set[Keyed]:
    folder = gradle_cache()
    if not folder.is_dir():
        raise DepbookError(f"Gradle has no cache in {folder}")
    names = (path.relative_to(folder).parts for path in folder.glob("*/*/*") if path.is_dir())
    return {parse_release(f"maven:{group}:{artifact}@{version}") for group, artifact, version in names}


def listed_releases(file: str) -> set[Keyed]:
    try:
        lines = [line.strip() for line in (sys.stdin.read() if file == "-" else read(Path(file))).splitlines()]
    except OSError as error:
        raise DepbookError(f"Can't read {file}: {error}") from error
    return {parse_release(line) for line in lines if line and not line.startswith("#")}


def advisories_in_use(project: Path, config: Table, options: argparse.Namespace) -> int:
    """Every version in the lock files and from Gradle, with all that comes along, and what else the options name."""
    places, decisions, usage = parse_places(options.places or []), load_decisions(project), Usage(project.parent)
    cached = cached_releases() if options.gradle_cache else set()
    options.no_gradle = options.no_gradle or options.gradle_cache
    if places:  # Gradle isn't run: what makes that unsafe may be in another place
        usage = read_usage(project, config, places)
    elif options.used:
        usage, decisions = look_at_use(project, config, options)
    named = {parse_package(package)[0] for package in options.packages}
    others = sources(project, config)
    releases = cached | releases_in_use(usage, {key for key, _ in cached})
    typed = listed_releases(options.file) - releases if options.file else set()  # nobody has installed these for sure
    copied = pinned_releases(usage, decisions, places, releases) if options.used else set()
    if named:  # an entry, with all that it covers

        def is_named(key: str) -> bool:
            return key in named or decided_in(decisions, key) in named

        releases, copied = ({each for each in some if is_named(each[0])} for some in (releases, copied))
        usage.foreign = [each for each in usage.foreign if is_named(each.key)]
    copied = {
        rename_pinned(each, usage, facts_for(project, config, decisions, each[0], others), releases, config)
        for each in sorted(copied)
    }
    typed |= copied - releases  # a person wrote those versions down
    releases |= typed
    if not releases and (places or named or not options.used):
        raise DepbookError("No versions there, so nothing was asked")
    usage.notes += without_lock(usage, {"npm", "pypi"} if cached else {"npm", "pypi", "maven"})
    private = {release for release in releases if is_private(release[0], config)}
    if private and not options.open:
        print(f"Private, so nobody was asked about: {', '.join(sorted({key for key, _ in private}))}")
    facts = {key: facts_for(project, config, decisions, key, others) for key, _ in releases}
    for (key, _), owner in usage.decided_as.items():
        facts[key] = facts[key] or facts_for(project, config, decisions, owner, others)
    options.result["private"] = sorted(written(*release) for release in private)
    problems = report_releases(releases - private, usage, facts, config, decisions, options, typed)
    options.result["foreign"], texts = judge_foreign(usage, decisions)
    for text in texts:
        problems.add("foreign")
        print(harmless_text(f"NO {text}"))
    options.result["unread"] = [*unread(usage)]
    for note in unread(usage):
        problems.add("unread")
        print(harmless_text(f"UNSURE {note}"))
    options.result["runtime_gaps"] = [*usage.runtime_gaps]
    options.result["accepted_gaps"] = [*usage.accepted_gaps]
    for text in [] if options.open else usage.accepted_gaps:
        print(harmless_text(f"Accepted in gradle_gaps: {text}"))
    for text in idle_settings(usage, config):
        print(text)
    options.result["unneeded"] = []
    if options.used and not (places or named or options.file or cached or options.since):
        keep_totals(project, usage, copied, options.result, problems)
        options.result["unneeded"] = unneeded_acceptances(usage, decisions, releases, private, options.result, problems)
    for each in options.result["unneeded"]:
        text = (
            f"{each['package']}: {each['name']} is accepted, but no source has it for a version in use. To take it back"
        )
        print(harmless_text(f"{text}: accept {each['package']} {each['name']} --drop"))
    if options.open:
        tell_open(problems - only_counted(options, config), options.result, usage.accepted_gaps)
    return conclude(problems, config, options.result, only_counted(options, config))


def unneeded_acceptances(
    usage: Usage,
    decisions: dict[str, Table],
    releases: set[Keyed],
    private: set[Keyed],
    result: Table,
    problems: set[str],
) -> list[dict[str, str]]:
    """Accepted advisories that no source has for any version in use. Silent where anything wasn't asked or seen."""
    if problems & {"no-answer", "unread"}:
        return []
    needs_gradle = not usage.gradle_ran and any(re.search(GRADLE_FILE, each.source) for each in usage.declared)
    told = {(each["package"], each["version"]): each for each in result["packages"]}
    named, unsure = {}, set()  # an entry -> the advisories on what it speaks for; the entries nobody can speak of
    for key, version in releases:
        owner = decided_in(decisions, usage.decided_as.get((key, version), key))
        answer = told.get((written(key), version))
        is_open_ended = needs_gradle and key.startswith("maven/")
        if (key, version) in private or is_open_ended or not answer or "no-source" in answer.get("problems", ()):
            unsure.add(owner)
            continue
        named.setdefault(owner, set()).update(name for each in answer["advisories"] for name in each["ids"])
    return [
        {"package": written(owner), "name": name}
        for owner in sorted(named.keys() - unsure)
        for name in decisions.get(owner, {}).get("accepted", {})
        if re.match(r"[A-Z]+-", name) and name not in named[owner]  # the others are warnings of check
    ]


def unlocked(usage: Usage, ecosystems: Collection[str]) -> dict[str, list[str]]:
    """{ecosystem: folders} where no lock file at the folder or above says what its packages bring along."""
    folders = {(each.key.split("/")[0], (usage.root / each.source).parent) for each in usage.declared}
    open_ends = {}
    for ecosystem, folder in sorted(folders):
        if ecosystem in ecosystems and not any(
            name == ecosystem and folder.is_relative_to(where) for name, where, _ in usage.locks
        ):
            open_ends.setdefault(ecosystem, []).append("the root" if folder == usage.root else usage.name(folder))
    return open_ends


def without_lock(usage: Usage, ecosystems: set[str]) -> list[str]:
    """What nobody could look up."""
    return [
        f"{ecosystem}: no lock file for {', '.join(names)}, so what its packages bring along wasn't checked"
        for ecosystem, names in unlocked(usage, ecosystems).items()
    ]


def report_releases(
    releases: set[Keyed],
    usage: Usage,
    facts: dict[str, Table],
    config: Table,
    decisions: dict[str, Table],
    options: argparse.Namespace,
    typed: Collection[Keyed] = (),
) -> set[str]:
    """Prints what the sources have on any of them, and returns the problems."""
    since = options.since
    known = [release for release in sorted(releases) if release[0].split("/")[0] in config["osv_ecosystems"]]
    listed, gaps = set(), []
    for url in config["osv_urls"] if known else []:
        try:
            listed |= osv_listed(url, known, config)
        except ODD as error:
            source = urllib.parse.urlsplit(url).netloc
            gaps.append(Gap(source, "", reason_of(error), f"{source}: no answer ({error})"))
    wanted = {
        key: version for key, version in known if not facts[key].get("repository") and not feeds_of(key, facts[key])[0]
    }
    own = {repository for key in facts.keys() - wanted.keys() for repository in feeds_of(key, facts[key])[0]}
    # An action also needs its name, its commit and the search for its fix
    reserve = len(own) + 5 * sum(key.startswith("github/") for key in facts)
    found, unread_keys, more = find_feeds(wanted, config, reserve)
    gaps += more
    unproven = [each for each in known if each in typed and (each[0] not in found or wanted[each[0]] != each[1])]
    with pool_of_threads() as pool:
        problems_found = pool.map(lambda each: why_unknown(*each, config), unproven)
        gaps += [
            Gap("registry", written(*each), "unknown-version", f"{each[0]}: {why}")
            for each, why in zip(unproven, problems_found, strict=True)
            if why
        ]
    silent, noisy = set(), []
    for key, version in sorted(releases):
        if key in found:
            facts[key] = facts[key] | {"repository": f"https://github.com/{found[key]}"}
        if (key, version) in known and (key, version) not in listed and not facts[key].get("renamed_to"):
            has_source = bool(feeds_of(key, facts[key])[0])
            if not has_source or (key in found and not is_in_feed(found[key], key, version)):  # odd ones are noisy
                silent |= set() if has_source or key in unread_keys else {key}
                continue
        noisy.append((key, version))

    def look_up(release: Keyed) -> Answer:
        key, version = release
        owner, places = decided_in(decisions, usage.decided_as.get(release, key)), usage.places.get(release, ())
        decision = decisions.get(owner, {})
        # Somebody installed what a lock file names, so it exists
        exists, pins = release not in typed, usage.pins.get(release, ())
        answer = look_up_advisories(key, version, facts[key], config, decision, exists, places, since, pins)
        title, *rest = answer.lines
        use = [f"  {text}"] if (text := runtime_text(usage, key, version)) else []
        data = answer.data | {
            "runtime": is_runtime(usage, key, version),
            "configurations": sorted(usage.unsorted.get(release, ())),
        }
        return answer._replace(lines=[title, *use, *rest], data=data)

    with pool_of_threads() as pool:
        # Packages of one repository, asked about at the same time, would each fetch its feed
        list(pool.map(try_feed, {repository for key, _ in noisy for repository in feeds_of(key, facts[key])[0]}))
        answers = dict(zip(noisy, pool.map(look_up, noisy), strict=True))
    if since:  # not knowing whether an old version is clean isn't news
        answers = {release: answer for release, answer in answers.items() if answer.found or answer.failed}
    problems = set().union(
        *(print_answer(answer, options.open, only_counted(options, config)) for answer in answers.values())
    )
    window = f" published since {since}" if since else ""
    if not options.open:
        nothing = len(releases) - len(answers)
        print(f"{len(releases)} versions in use. For {nothing} of them no source had anything{window}")
    if silent and not options.open:
        print(f"Only OSV was asked, as no readable GitHub repository is known, about: {', '.join(sorted(silent))}")
    for gap in gaps:
        problems.add("no-answer")
        print(harmless_text(f"UNSURE {gap.text}"))
    quiet = [
        {"package": written(key), "version": version, "files": sorted(usage.places.get((key, version), ()))}
        | {"advisories": [], "runtime": is_runtime(usage, key, version)}
        | {"configurations": sorted(usage.unsorted.get((key, version), ()))}
        for key, version in sorted(releases - answers.keys())
    ]
    told = [answer.data for answer in answers.values()]
    tell_tally(told, options.result, options.open)
    options.result |= {
        "asked": len(releases),
        "packages": told + quiet,
        "unanswered": [gap._asdict() for gap in gaps] + [gap for each in told for gap in each["unanswered"]],
        "osv_only": [written(key) for key in sorted(silent)],
    }
    return problems


def is_in_feed(repository: str, key: str, version: str) -> bool:
    """Whether the project's own feed has anything on this version, be it only "can't tell"."""
    try:
        return any(each["affected"] is not False for each in feed_reports(repository, key, version)[0])
    except ODD:  # find_feeds has said so
        old = kept_feed(repository)
        return not old or any(
            each["affected"] is not False for each in feed_reports(repository, key, version, old[0])[0]
        )


def osv_listed(url: str, releases: list[Keyed], config: Table) -> set[Keyed]:
    """Those of the releases that one OSV database has any advisory for. One call asks about a thousand."""
    listed = set()
    for start in range(0, len(releases), 1000):
        part = releases[start : start + 1000]
        queries = [
            {
                "package": {"ecosystem": config["osv_ecosystems"][key.split("/")[0]], "name": name_of(key)},
                "version": version,
            }
            for key, version in part
        ]
        results = fetch(f"{url.rstrip('/')}/v1/querybatch", {"queries": queries})[0].get("results", [])
        if len(results) != len(part):
            raise ValueError(f"{len(results)} answers to {len(part)} questions")
        listed |= {release for release, answer in zip(part, results, strict=True) if answer}
    return listed


# --- The state of the whole project in numbers, from files only


WITH_LOCKS = ("npm", "pypi", "maven")  # where a lock file or Gradle says what comes along
STATS_SEVERITIES = (*reversed(SEVERITIES), "unknown")  # the worst first
USES = {
    "runtime_high": "runtime, high or critical",
    "runtime_other": "runtime, lower or unknown",
    "not_runtime": "not at runtime",
    "unknown": "not known",
}


def count_in_use(usage: Usage) -> dict[str, Table]:
    """{ecosystem: its packages}. transitive is None when nothing says what comes along, never 0."""
    direct = {each.key for each in usage.declared}
    transitive = set().union(*(versions for _, _, versions in usage.locks)) - direct
    open_ends = unlocked(usage, WITH_LOCKS)
    counts = {}
    for ecosystem in sorted({key.split("/")[0] for key in direct | transitive}):
        start = f"{ecosystem}/"
        brought = sum(key.startswith(start) for key in transitive)
        complete = ecosystem in WITH_LOCKS and ecosystem not in open_ends
        counts[ecosystem] = {
            "direct": sum(key.startswith(start) for key in direct),
            "transitive": brought if brought or complete else None,
            "complete": complete,
            "as_of": None,
        }
    return counts


def last_run(project: Path) -> str:
    """The name under which this machine keeps the totals of the last advisories --used."""
    return f"advisories --used {project.resolve()}"


def keep_totals(project: Path, usage: Usage, copied: Collection[Keyed], result: Table, problems: set[str]) -> None:
    declared = {written(each.key) for each in usage.declared}
    copies = {written(key) for key, _ in copied} - declared
    brought_by, severities, runtime = {}, {}, {}  # of each open advisory
    for package in result["packages"]:
        name = package["package"]
        how = "direct" if name in declared else "copied" if name in copies else "transitive"
        for advisory in package["advisories"]:
            if advisory["counts"]:
                brought_by.setdefault(advisory["id"], set()).add(how)
                severities.setdefault(advisory["id"], set()).add(advisory["severity"])
                runtime.setdefault(advisory["id"], set()).add(package.get("runtime"))
    # One that comes in several ways counts once, for the way that is easiest to change
    ways = collections.Counter(
        next(way for way in ("direct", "copied", "transitive") if way in found) for found in brought_by.values()
    )
    worst_of = {name: next(level for level in STATS_SEVERITIES if level in found) for name, found in severities.items()}
    levels = collections.Counter(worst_of.values())
    uses = collections.Counter(
        ("runtime_high" if worst_of[name] in ("critical", "high") else "runtime_other")
        if True in found
        else "unknown"
        if None in found
        else "not_runtime"
        for name, found in runtime.items()
    )
    tally = result["tally"] | {f"open_{way}": ways[way] for way in ("direct", "copied", "transitive")}
    tally["open_by_severity"] = {level: levels[level] for level in STATS_SEVERITIES}
    tally["open_by_use"] = {use: uses[use] for use in USES}
    gaps = sorted(problems & {"no-answer", "no-source", "unread"})
    totals = {"asked": today().isoformat(), "advisories": tally, "gaps": gaps}
    if usage.gradle_ran:
        asked_for = [[each.key, each.spec, each.source] for each in usage.declared if each.key.startswith("maven/")]
        totals["gradle"] = {"builds": usage.builds, "declared": asked_for}
    remember(last_run(project), totals)


def with_gradle(usage: Usage, builds: list[Table]) -> Usage:
    """The same use, with the versions that Gradle resolved the last time it was asked."""
    known = copy.copy(usage)
    known.locks = [lock for lock in usage.locks if lock[0] != "maven"]
    known.places = {
        release: {*places} for release, places in usage.places.items() if not release[0].startswith("maven/")
    }
    known.gradle_ran = True
    for each in builds:
        known.lock("maven", usage.root / each["folder"] / "gradlew", each["releases"], each["place"])
    return known


def survey(project: Path) -> Table:
    """What the files of one project say, and the totals kept from its last advisories --used."""
    config, decisions = load_config(project), load_decisions(project)
    usage, kept = read_usage(project, config), recall(last_run(project))
    gradle = kept.get("gradle") if any(each.key == "generic/gradle" for each in usage.declared) else None
    asked_for, now = gradle["declared"] if gradle else [], usage
    if gradle:
        usage = with_gradle(usage, gradle["builds"])
    in_use = count_in_use(usage)
    if gradle and "maven" in in_use:
        in_use["maven"]["as_of"] = kept["asked"]
    verdicts: dict[str, set[int | None]] = {}
    for each in usage.declared:
        # Gradle's answer is only good for what the files still say the same way
        known = usage if [each.key, each.spec, each.source] in asked_for else now
        verdicts.setdefault(each.key, set()).update(verdict for verdict, _, _ in judge(each, known, decisions))
    direct = collections.Counter(
        "not_approved" if NO in found else "approved" if found == {OK} else "unsure" for found in verdicts.values()
    )
    brought = set().union(*(versions for _, _, versions in usage.locks)) - verdicts.keys()
    rejected = [key for key in brought if decisions.get(decided_in(decisions, key), {}).get("status") == "rejected"]
    attention = collections.Counter(kind for kind, _, _ in stale_findings(project, config))
    return {
        "decisions": dict(collections.Counter(each.get("status", "?") for each in decisions.values()).most_common()),
        "scopes": dict(collections.Counter(each.get("scope", "?") for each in decisions.values()).most_common()),
        "ecosystems": dict(collections.Counter(key.split("/")[0] for key in decisions).most_common()),
        "in_use": in_use,
        "direct": {name: direct[name] for name in ("approved", "not_approved", "unsure")},
        "transitive_rejected": len(rejected),
        "copied_files": sum("sha256" in pin for each in decisions.values() for pin in each.get("pinned", {}).values()),
        "advisories": kept["advisories"] | {"asked": kept["asked"], "gaps": kept["gaps"]} if kept else None,
        "attention": {"unreviewed": len(unreviewed(project))}
        | {name: attention[name] for name in ("facts", "proposed", "accepted", "reminder")},
        "unread": len(unread(usage)),
    }


STATS_WIDTH = 27  # of the first column, for the longest name below
ATTENTION = {
    "unreviewed": "no trust analysis",
    "facts": "old or unchecked facts",
    "proposed": "waiting over {days} days",
    "accepted": "expired acceptances",
    "reminder": "due reminders",
}


def at_least(count: int, is_whole: bool) -> str:
    """Never a number that looks whole and isn't."""
    if is_whole:
        return str(count)
    return f"{count}+" if count else "?"


def transitive_cell(counts: Collection[Table]) -> str:
    """Of one ecosystem or of several."""
    return at_least(sum(each["transitive"] or 0 for each in counts), all(each["complete"] for each in counts))


def not_approved_cell(direct: dict[str, int]) -> str:
    return at_least(direct["not_approved"], not direct["unsure"])


def totals_in(found: Table) -> tuple[str, str, str]:
    """Decided, direct and transitive."""
    locking = [each for ecosystem, each in found["in_use"].items() if ecosystem in WITH_LOCKS]
    direct = sum(each["direct"] for each in found["in_use"].values())
    return str(sum(found["decisions"].values())), str(direct), transitive_cell(locking)


def print_table(rows: Sequence[tuple[str, ...]]) -> None:
    """The first column to the left, numbers to the right."""
    widths = [max(len(row[column]) for row in rows) for column in range(len(rows[0]))]
    widths[0] = max(widths[0], STATS_WIDTH)
    for first, *cells in rows:
        numbers = [f"{cell:>{width}}" for cell, width in zip(cells, widths[1:], strict=True)]
        print(harmless_text("  ".join([f"{first:<{widths[0]}}", *numbers])))


def print_counts(title: str, counts: Mapping[str, int | str]) -> None:
    print(f"\n{title}")
    for name, count in counts.items():
        print(f"  {name:<{STATS_WIDTH - 2}}  {count:>7}")


def print_packages(found: Table) -> None:
    decided, in_use = found["ecosystems"], found["in_use"]
    rows = [("Packages", "decided", "direct", "transitive")]
    for ecosystem in sorted(decided.keys() | in_use.keys()):
        each = in_use.get(ecosystem)
        brought = transitive_cell([each]) if each and ecosystem in WITH_LOCKS else "-"
        direct = each["direct"] if each else 0
        rows.append((f"  {ecosystem}", str(decided.get(ecosystem, 0)), str(direct), brought))
    print_table([*rows, ("  total", *totals_in(found))])
    cells = {row[-1] for row in rows[1:]}
    if "?" in cells:
        print("  ? no lock file says what comes along")
    if any(cell.endswith("+") for cell in cells):
        print("  + at least: a lock file is missing somewhere")
    for ecosystem, each in in_use.items():
        if each["as_of"]:
            print(f"  {ecosystem}: transitive as of {each['as_of']}")


def stats(options: argparse.Namespace) -> int:
    """Only tells: audit, advisories and stale are the checks that fail. Asks nobody and runs nothing."""
    if options.all:
        return stats_of_all(options)
    project = find_project()
    found = survey(project)
    options.result |= found
    print_packages(found)
    print_counts("Decisions", {"approved": 0, "proposed": 0, "rejected": 0} | found["decisions"])
    print_counts("Purpose", dict.fromkeys(SCOPES, 0) | found["scopes"])
    direct, tally = found["direct"], found["advisories"]
    in_use: dict[str, int | str] = {"direct, approved": direct["approved"]}
    in_use["direct, not approved"] = not_approved_cell(direct)
    in_use |= {"direct, can't tell": direct["unsure"], "transitive, rejected here": found["transitive_rejected"]}
    print_counts("In use", in_use | {"copied files": found["copied_files"], "unread": found["unread"]})
    if direct["unsure"]:
        print("  ? and +: some versions are only known after advisories --used has asked Gradle, or never")
    if tally:
        counts = {"answered": tally["answered"], "open, direct": tally["open_direct"]}
        counts |= {"open, copied": tally.get("open_copied", 0), "open, transitive": tally["open_transitive"]}
        print_counts(f"Advisories, as of {tally['asked']}", counts)
    else:
        print("\nAdvisories\n  not asked on this machine yet: advisories --used")
    if tally and tally["gaps"]:
        # "unread" above counts files. Here it is mostly Gradle that didn't run
        gaps = ["versions unknown" if gap == "unread" else gap for gap in tally["gaps"]]
        print(f"  Not everything was answered: {', '.join(gaps)}")
    if tally and "open_by_severity" in tally:
        print_counts("Open, by severity", tally["open_by_severity"])
    elif tally:  # kept by 0.10.0
        print("\nOpen, by severity\n  not known yet: advisories --used")
    if tally and "open_by_use" in tally:
        print_counts("Open, by use", {USES[use]: count for use, count in tally["open_by_use"].items()})
    elif tally:  # kept by 0.10.1
        print("\nOpen, by use\n  not known yet: advisories --used")
    days = load_config(project)["proposed_days"]
    print_counts("Attention", {text.format(days=days): found["attention"][name] for name, text in ATTENTION.items()})
    if found["unread"]:
        print("\nWhat is unread may make these numbers too low: audit --no-gradle names it")
    return OK


def stats_of_all(options: argparse.Namespace) -> int:
    """One line for each project this machine knows. 2 when one of them can't be read."""
    here, folders = nearest_project(), load_repos()
    if here and here.parent.resolve() not in {folder.resolve() for folder in folders.values()}:
        folders = {f"{here.parent.name} (here)": here.parent} | folders
    if not folders:
        raise DepbookError("This machine knows no projects: repos add <folder>")
    projects, unreadable = [], []
    rows = [
        ("Project", "decided", "direct", "transitive", "not approved", "open", "high+", "asked", "attention", "unread")
    ]
    for name, folder in folders.items():
        try:
            if not (folder / ".depbook").is_dir():
                raise DepbookError("no .depbook folder")
            found = survey(folder / ".depbook")
        except (DepbookError, *ODD) as error:
            projects.append({"name": name, "folder": folder, "error": str(error)})
            unreadable.append(f"UNSURE {name}: can't read {folder}: {error}")
            continue
        projects.append({"name": name, "folder": folder, "error": None} | found)
        tally = found["advisories"]
        # A + where a source or a file didn't answer, so there may be more
        opened = f"{tally['open']}{'+' if tally['gaps'] else ''}" if tally else "?"
        severities = tally.get("open_by_severity") if tally else None
        # An unknown severity may be a high one
        severe = (
            f"{severities['critical'] + severities['high']}{'+' if severities['unknown'] else ''}"
            if severities
            else "?"
        )
        asked = tally["asked"] if tally else "never"
        numbers = (not_approved_cell(found["direct"]), opened, severe, asked)
        rows.append((name, *totals_in(found), *numbers, str(sum(found["attention"].values())), str(found["unread"])))
    print_table(rows)
    cells = {cell for row in rows[1:] for cell in row[1:]}
    if "?" in cells:
        print("? unknown: no lock file says the versions or what comes along, or advisories --used has to run here")
    if any(cell.endswith("+") for cell in cells):
        print("+ at least: a lock file is missing, not everything was answered, or a severity is unknown")
    for line in unreadable:
        print(harmless_text(line))
    options.result["projects"] = projects
    return UNSURE if unreadable else OK


# --- Commands that read


def show(options: argparse.Namespace) -> int:
    key, _ = parse_package(options.package)
    project = find_project()
    owner = decided_in(load_decisions(project), key)
    if owner != key:
        print(f"{key} is covered by {owner}\n")
        key = owner
    decision = entry(project / "decisions", key)
    options.result |= {"package": written(key), "decision": None, "facts": None}
    if decision.exists():
        found, body = split_entry(decision)
        options.result["decision"] = found | {"text": body}
        print(f"## This project's decision\n\n{read(decision)}")
        accepted = found.get("accepted", {}).values()
        lapsed = sum(map(expired, accepted))
        options.result["accepted"] = {"holding": len(accepted) - lapsed, "expired": lapsed}
        if accepted:
            print(f"Accepted advisories and warnings: {len(accepted)}, expired: {lapsed}\n")
    else:
        print("## This project has no decision: not approved here\n")
    whose, facts = find_facts(project, load_config(project), key)
    if facts:
        found, body = split_entry(facts)
        options.result["facts"] = found | {"from": whose, "text": body}
        print(f"## Facts, from {whose}\n\n{read(facts)}")
        return OK
    print("## Nobody has facts on it")
    return OK if decision.exists() else NO


def list_entries(options: argparse.Namespace) -> int:
    project = find_project()
    decided, known = keys(project / "decisions"), keys(project / "book")
    packages = options.result["packages"] = []
    if options.accepted:
        return list_accepted(project, options)
    for key in unreviewed(project) if options.unreviewed else sorted({*decided, *known}):
        line, facts = f"{key}: no decision", {}
        if key in decided:
            facts = header(entry(project / "decisions", key))
            versions = " or ".join(facts.get("versions", []))
            line = f"{key}: {facts.get('status', '?')} {versions} ({facts.get('scope', '?')}, {facts.get('date', '?')})"
        if key not in known:
            line += ", no facts"
        if options.text.lower() in line.lower():
            print(line)
            told = {name: facts.get(name) for name in ("status", "versions", "scope", "date")}
            packages.append({"package": written(key)} | told | {"has_facts": key in known})
    return OK


def list_accepted(project: Path, options: argparse.Namespace) -> int:
    """Every advisory and warning that doesn't count, for a person, or for a script that keeps another tool's list."""
    del options.result["packages"]
    found = options.result["accepted"] = []
    for key, decision in load_decisions(project).items():
        for name, terms in decision.get("accepted", {}).items():
            last = terms["until"] - datetime.timedelta(1) if "until" in terms else None
            until = f", until {last} and including it" if last else ""
            until = f", over since {terms['until']}" if expired(terms) else until
            where = f" in {', '.join(terms['in'])}" if "in" in terms else ""
            which = f" for {' or '.join(terms['versions'])}" if "versions" in terms else ""
            line = harmless_text(f"{written(key)} {name}{where}{which}{until}: {terms['reason']}")
            if options.text.lower() not in line.lower():
                continue
            print(line)
            told = {"package": written(key), "id": name, "reason": terms["reason"]}
            told |= {"versions": terms.get("versions"), "in": terms.get("in"), "covers": decision.get("covers", [])}
            found.append(told | {"until": terms.get("until"), "last_day": last, "expired": expired(terms)})
    return OK


# Words of a trust analysis. Facts without any of them were never looked into
ANALYSIS = r"(?i)\b(maintainers?|contributors?|downloads?|stars?)\b"


def unreviewed(project: Path) -> list[str]:
    """The approved packages whose facts lack a trust analysis."""
    found = []
    for key in keys(project / "decisions"):
        if header(entry(project / "decisions", key)).get("status") != "approved":
            continue
        copy = entry(project / "book", key)
        text = split_entry(copy)[1] if copy.exists() else ""
        if not re.search(ANALYSIS, re.sub(r"^TODO:.*$", "", text, flags=re.MULTILINE)):
            found.append(key)
    return found


def check(options: argparse.Namespace) -> int:
    key, version = parse_release(options.package)
    project = find_project()
    config = load_config(project)
    decisions = load_decisions(project)
    owner, places = decided_in(decisions, key), parse_places([options.place] if options.place else [])
    facts = facts_for(project, config, decisions, key)
    decision = decisions.get(owner, {})
    approved, why = approval(decision, version, *places)
    options.result |= {"package": written(key), "version": version, "approved": approved == OK, "why": why}
    options.result |= {"decided_by": written(owner) if decision else None, "warnings": [], "notes": []}
    print(why if owner == key else f"{why}, by {owner}, which covers it")
    key = asked_as(key, facts)
    if facts.get("package"):
        print(f"Asked about as {written(key, version)}")
    if is_private(key, config):
        print("Private here, so nobody was asked about it")
        return worst({approved, UNSURE})
    accepted = accepted_here(decision, version, places)
    verdicts, release, problem = {approved}, Release(), ""
    try:
        release = look_up_release(key, version, config)
    except (OSError, ValueError, LookupError) as error:
        problem = f"no answer ({error})"
    verdicts.add(report_age(key, version, decision, config, release, problem, options.result))
    if problem and key.startswith(("npm/", "pypi/")):
        print(f"Release: {problem}, so nobody looked for signs of a hijack")
        verdicts.add(UNSURE)
    for note in release.notes:
        options.result["notes"].append(note)
        print(f"Release: {note}")
    verdicts.add(report_warnings(release.warnings, accepted, options.result))
    for repository in feeds_of(key, {"repository": facts.get("repository", "")})[0][:1]:
        try:
            verdicts.add(report_warnings(look_up_project(repository, facts, release, config), accepted, options.result))
        except (OSError, ValueError) as error:
            options.result["notes"].append(f"no answer from github.com/{repository} ({error})")
            print(f"Project: no answer from github.com/{repository} ({error})")
            verdicts.add(UNSURE)
    exists = bool(release.published)
    answer = look_up_advisories(key, version, facts, config, decision, exists, places)
    verdicts.add(verdict_of(print_answer(answer)))
    options.result |= {name: answer.data[name] for name in ("asked", "advisories", "unanswered", "problems")}
    return worst(verdicts)


def accepted_here(decision: Table, version: str, places: Collection[str] = ()) -> set[str]:
    return {name for name, terms in decision.get("accepted", {}).items() if not why_lapsed(terms, version, places)}


def why_lapsed(terms: Table, version: str, places: Collection[str] = ()) -> str:
    """Why an acceptance doesn't hold for this version today in all these places, or nothing when it does."""
    if expired(terms):
        return f"accepted until {terms['until']}"
    if "in" in terms and not (places and all(is_in(place, terms["in"]) for place in places)):
        return f"accepted only in {' and '.join(terms['in'])}"
    if "versions" not in terms or together([in_range(version, spec) for spec in terms["versions"]], all_of=False):
        return ""
    return f"accepted only for {' or '.join(terms['versions'])}"


def expired(terms: Table) -> bool:
    """An accepted advisory counts again from its until day on."""
    return "until" in terms and terms["until"] <= today()


def approval(decision: Table, version: str, place: str = "") -> tuple[int, str]:
    """(verdict, why). place: the file or folder that uses it, for versions approved only somewhere."""
    if not decision:
        return NO, "Not approved: this project has no decision"
    versions = decision.get("versions", [])
    if decision.get("status") != "approved":
        return NO, f"Not approved: the decision is '{decision.get('status')}'"
    only = decision.get("only", {})
    here = [spec for spec in versions if spec not in only or is_in(place, only[spec])]
    answer = together([in_range(version, spec) for spec in here], all_of=False)
    elsewhere = [spec for spec in versions if spec not in here and in_range(version, spec)]
    if elsewhere and not answer:
        folders = " and ".join(dict.fromkeys(folder for spec in elsewhere for folder in only[spec]))
        if not place:
            return UNSURE, f"Approved only in {folders}: say where you use it with --in"
        return NO, f"Not approved in {place}: {version} is only for {folders}"
    versions = here
    if answer and (number(version) or ((), False))[1] and version not in versions:
        answer = None  # a range doesn't approve its pre-releases
    if answer:
        return OK, f"Approved: {' or '.join(versions)}, {decision.get('date')}"
    if answer is None:
        return UNSURE, f"Can't tell: compare {version} with {' or '.join(versions)} by hand"
    pending = decision.get("pending", {})
    waits = any(in_range(version, spec) for spec in pending.get("versions", []))
    more = f". Proposed {pending['date']}, and waiting for a yes" if waits else ""
    return NO, f"Not approved: {version} is outside {' or '.join(versions) or 'every range: none is given'}{more}"


def advisories(options: argparse.Namespace) -> int:
    options.since = parse_day(options.since) if options.since else None
    is_whole = options.used or options.gradle_cache or options.file
    project = nearest_project() if options.packages and not is_whole else find_project()
    config = load_config(project)
    if options.places and not options.used:
        raise DepbookError("--in narrows --used: write both")
    if is_whole:
        if options.packages and (options.gradle_cache or options.file):
            raise DepbookError("--from and --gradle-cache say what to ask about: leave the packages out")
        if any(parse_package(package)[1] for package in options.packages):
            raise DepbookError("--used says which versions: leave them out")
        return advisories_in_use(find_project(), config, options)
    if options.packages:
        wanted = [parse_package(package) for package in options.packages]
    else:
        book = find_project() / "book"
        wanted = [(key, header(entry(book, key)).get("reviewed")) for key in keys(book)]
    problems, decisions = set(), load_decisions(project) if project else {}
    told = {"asked": 0, "packages": [], "private": [], "unanswered": [], "osv_only": [], "unread": [], "foreign": []}
    options.result |= told
    for key, version in wanted:
        if not version:
            told["unread"].append(f"{written(key)}: no version to ask about")
            print(f"Advisories for {key}: no version to ask about")
            problems.add("unread")
            continue
        facts = facts_for(project, config, decisions, key)
        if is_private(key, config) or is_private(asked_as(key, facts), config):
            told["private"].append(written(key, version))
            print(f"Advisories for {key}@{version}: private here, so nobody was asked")
            problems.add("no-source")
            continue
        decision = decisions.get(decided_in(decisions, key), {})
        places = pinned_places(project, config, decisions, key, version) if project else ()
        asked = asked_as(key, facts)
        answer = look_up_advisories(asked, version, facts, config, decision, False, places, options.since)
        if options.since and not answer.found and not answer.failed:  # as for --used: what is old isn't news
            answer = answer._replace(problems=set())
        problems |= print_answer(answer, options.open, only_counted(options, config))
        told["packages"].append(answer.data)
        told["unanswered"] += answer.data["unanswered"]
        if options.packages and decisions.get(key, {}).get("covers") and not options.open:
            print(f"  It covers more packages. For those in use: advisories --used {written(key)}")
    tell_tally(told["packages"], options.result, options.open)
    options.result["asked"] = len(told["packages"])
    if options.open:
        tell_open(problems - only_counted(options, config), options.result)
    return conclude(problems, config, options.result, only_counted(options, config))


def stale_findings(project: Path, config: Table) -> list[tuple[str, str, str]]:
    """[(kind, key, text)] of what needs another look today, by its dates."""
    findings = []
    for key in keys(project / "book"):
        checked = header(entry(project / "book", key)).get("checked")
        if not checked:
            findings.append(("facts", key, "nobody has checked its facts"))
        elif (today() - checked).days > config["stale_days"]:
            findings.append(("facts", key, f"facts checked {(today() - checked).days} days ago"))
    for key in keys(project / "decisions"):
        decision = header(entry(project / "decisions", key))
        findings += [
            ("reminder", key, f"reminder of {day}: {text}")
            for day, text in sorted(decision.get("remind", {}).items())
            if parse_day(day) <= today()
        ]
        findings += [
            ("accepted", key, f"{name} was accepted until {terms['until']}: {terms['reason']}")
            for name, terms in decision.get("accepted", {}).items()
            if expired(terms)
        ]
        if decision.get("status") == "proposed" and (today() - decision["date"]).days > config["proposed_days"]:
            findings.append(("proposed", key, f"proposed {decision['date']}, still waiting for a yes or a no"))
        pending = decision.get("pending", {})
        if pending and (today() - pending["date"]).days > config["proposed_days"]:
            versions = " or ".join(pending["versions"])
            findings.append(
                ("proposed", key, f"{versions} proposed {pending['date']}, still waiting for a yes or a no")
            )
    return findings


def ending_acceptances(project: Path, config: Table) -> list[Table]:
    """Those that count again within accept_warn_days: from that day on a gate in CI fails for everybody."""
    decisions = {key: header(entry(project / "decisions", key)) for key in keys(project / "decisions")}
    return [
        {"package": written(key), "name": name, "until": terms["until"], "days": days, "reason": terms["reason"]}
        for key, decision in decisions.items()
        for name, terms in decision.get("accepted", {}).items()
        if "until" in terms and 0 < (days := (terms["until"] - today()).days) <= config["accept_warn_days"]
    ]


def stale(options: argparse.Namespace) -> int:
    """Offline: advisories finds the new ones."""
    project = find_project()
    config = load_config(project)
    findings = stale_findings(project, config)
    print("\n".join(f"{key}: {text}" for _, key, text in findings) or "Nothing is stale")
    options.result["findings"] = [{"kind": kind, "package": written(key), "text": text} for kind, key, text in findings]
    options.result["ending"] = ending = ending_acceptances(project, config)
    for each in ending:
        days = "1 day" if each["days"] == 1 else f"{each['days']} days"
        warn(f"{each['package']}: {each['name']} counts again in {days}, from {each['until']} on: {each['reason']}")
    return conclude({"stale"} if findings else set(), config, options.result)


SECRETS = (
    r"\b(AKIA|ASIA)[0-9A-Z]{16}\b|\bgh[pousr]_\w{30,}|\bgithub_pat_\w{20,}|\bglpat-[\w-]{20,}|\bnpm_\w{30,}"
    r"|\bpypi-[\w-]{50,}|\bxox[abeprs]-[\w-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY|://[^/\s:@]+:[^/\s:@]+@"
)


def lint(options: argparse.Namespace) -> int:
    """Whether the files themselves are in order. Offline."""
    project = find_project()
    config = load_config(project)
    findings = []
    for folder, fields in ((project / "book", FACT_FIELDS), (project / "decisions", DECISION_HEADER)):
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                name = path.relative_to(project).as_posix()
                findings += [f"{name}: {problem}" for problem in lint_entry(path, folder, fields, config)]
    for key in keys(project / "decisions"):
        findings += [f"{key}: {problem}" for problem in lint_approved(project, key, config)]
    print("\n".join(findings) or "Everything is in order")
    options.result["findings"] = findings
    return NO if findings else OK


def lint_entry(path: Path, folder: Path, fields: Table, config: Table) -> list[str]:
    key = path.relative_to(folder).as_posix().removesuffix(".md")
    if path.suffix != ".md" or "/" not in key:
        return ["not an entry. They are named <ecosystem>/<package>.md"]
    problems = []
    try:
        expected = parse_package(f"{key.split('/')[0]}:{name_of(key)}")[0]
        if expected != key:
            problems.append(f"commands look for it in {expected}.md")
    except DepbookError as error:
        problems.append(str(error))
    text = read(path)
    if re.search(r"^(<<<<<<<|>>>>>>>) ", text, re.MULTILINE):
        problems.append("an unfinished merge")
    if re.search(SECRETS, text):
        problems.append("looks like it holds a password, a token or a key")
    if fields is FACT_FIELDS:  # other projects take these
        for word in config["private_words"]:
            try:
                found = re.search(word, text)
            except re.error as error:
                raise DepbookError(f"private_words: {word}: {error}") from error
            if found:
                problems.append(f"facts must hold nothing private, but have {found[0]}")
    try:
        facts = header(path)
    except DepbookError as error:
        return [*problems, str(error).removeprefix(f"{path}: ")]
    for name, value in facts.items():
        if name not in fields:
            problems.append(f"{name} is unknown. Known: {', '.join(fields)}")
        elif type(value) is not type(fields[name]):
            problems.append(f"{name} is of the wrong type")
            facts = facts | {name: fields[name]}  # reported, so the checks below needn't trip over it
    return problems + (lint_facts(facts, config, key) if fields is FACT_FIELDS else lint_decision(facts))


def lint_facts(facts: Table, config: Table, key: str) -> list[str]:
    problems, stated = [], facts.get("license")
    if stated and config["licenses"] and not is_license_allowed(stated, config["licenses"]):
        problems.append(f"license {stated} isn't among those allowed: {', '.join(config['licenses'])}")
    for name in ("package", "renamed_to"):
        try:
            other, version = parse_package(facts[name]) if facts.get(name) else ("", None)
        except DepbookError as error:
            problems.append(f"{name}: {error}")
            continue
        if version or other == key:
            problems.append(f"{name}: name another package, without a version")
    return problems


def is_license_allowed(stated: str, allowed: list[str]) -> bool:
    """'MIT OR GPL-3.0-only' needs one of them, 'MIT AND Zlib' both."""
    if stated in allowed:
        return True
    return any(
        all(part.strip("() ") in allowed for part in re.split(r"\s+AND\s+", choice))
        for choice in re.split(r"\s+OR\s+", stated)
    )


def lint_decision(decision: Table) -> list[str]:
    is_accepted_only = decision.get("status") == ACCEPTED_ONLY
    needed = ("status", "date", "accepted") if is_accepted_only else ("versions", "scope", "status", "date")
    problems = [f"{name} is missing" for name in needed if not decision.get(name)]
    if decision.get("status") not in (None, "", "proposed", "approved", "rejected", ACCEPTED_ONLY):
        problems.append(f"status {decision['status']} is none of proposed, approved, rejected, {ACCEPTED_ONLY}")
    pending = decision.get("pending", {})
    if pending and (
        any(type(pending.get(name)) is not type(value) for name, value in PENDING_FIELDS.items())
        or not is_readable_list(pending["versions"])
    ):
        problems.append(f"pending: needs {', '.join(PENDING_FIELDS)}, of the right types")
    if "in" in pending and not is_list_of_places(pending["in"]):
        problems.append("pending: in is a list of folders or files")
    if decision.get("scope") not in (None, "", *SCOPES):
        problems.append(f"scope {decision['scope']} is none of {', '.join(SCOPES)}")
    problems += [f"can't read the range {spec}" for spec in decision.get("versions", []) if not is_readable(spec)]
    for day in decision.get("remind", {}):
        try:
            datetime.date.fromisoformat(day)
        except ValueError:
            problems.append(f"remind: {day} is not a date")
    for name, terms in decision.get("accepted", {}).items():
        if not isinstance(terms, dict) or not terms.get("reason"):
            problems.append(f"accepted {name} has no reason")
        elif type(terms.get("until", datetime.date.min)) is not datetime.date:
            problems.append(f"accepted {name}: until is not a date")
        elif "versions" in terms and not is_readable_list(terms["versions"]):
            problems.append(f"accepted {name}: can't read its versions, a list of ranges")
        elif "in" in terms and not is_list_of_places(terms["in"]):
            problems.append(f"accepted {name}: in is a list of folders or files")
    problems += [f"covers {each}" for each in map(pattern_problem, decision.get("covers", [])) if each]
    for parent in decision.get("via", []):
        try:
            parse_package(parent)
        except DepbookError as error:
            problems.append(f"via: {error}")
    for spec, places in decision.get("only", {}).items():
        if spec not in decision.get("versions", []):
            problems.append(f"only: {spec} is none of its versions")
        elif not is_list_of_places(places):
            problems.append(f"only {spec}: needs a list of folders or files")
    for file, terms in decision.get("pinned", {}).items():
        if not isinstance(terms, dict) or bool(terms.get("sha256")) == bool(terms.get("text")):
            problems.append(f"pinned {file}: needs a sha256 or a text")
        elif any(name not in PIN_FIELDS or not isinstance(value, str) for name, value in terms.items()):
            problems.append(f"pinned {file}: takes only {', '.join(PIN_FIELDS)}, all of them texts")
    if decision.get("first") and isinstance(decision["first"], dict) and first_problem(decision["first"]):
        problems.append(f"first: {first_problem(decision['first'])}")
    for name in ("added", "updated"):
        problems += [f"{name}: {each} is unknown" for each in decision.get(name, {}) if each not in ORIGIN_FIELDS]
    return problems


def is_list_of_places(places: typing.Any) -> bool:
    return isinstance(places, list) and bool(places) and all(isinstance(place, str) and place for place in places)


def is_readable_list(specs: typing.Any) -> bool:
    return isinstance(specs, list) and bool(specs) and all(is_readable(spec) for spec in specs)


def is_readable(spec: typing.Any) -> bool:
    """Whether check can compare with it. A plain version, a commit or a digest always works: it must be equal."""
    if not isinstance(spec, str) or re.search(r"\*|\|\||\.x\b", spec):
        return False
    if not re.match(r"[\[(~^<>=!]", spec):
        return True
    return all(number(version) or build_tag(version) for _, version in bounds(spec) or [("", "unreadable")])


FIRST_FIELDS = {"by": "", "link": "", "date": datetime.date.min, "versions": [], "covers": [], "folders": []}


def approver_problem(key: str, decision: Table, config: Table) -> str:
    ecosystem, level = key.split("/")[0], config["approvers_decide"]
    wanted = config["approvers"].get(ecosystem)
    if not wanted or level == "none" or is_yes_of(wanted, decision):
        return ""
    question = f"{ecosystem}: packages" if level == "all" else new_question(wanted, decision, ecosystem, level)
    if question:
        return f"only {wanted} approves {question}, with a --link to where that is written"
    return "" if decision.get("by") else f"say with --by who approves the update of what {wanted} approved"


def is_yes_of(approver: str, said: typing.Any) -> bool:
    return isinstance(said, dict) and said.get("by") == approver and bool(said.get("link"))


def new_question(approver: str, decision: Table, ecosystem: str, level: str) -> str:
    """What the approver hasn't said yes to; empty for an update."""
    first = decision.get("first") or {}
    if not is_yes_of(approver, first) or first_problem(first) or first.get("covers", []) != decision.get("covers", []):
        return f"new {ecosystem}: packages"
    if is_wider(decision, first):
        return f"{ecosystem}: packages for more folders"
    if level == "major" and not all(is_known_major(spec, first["versions"]) for spec in decision.get("versions", [])):
        return f"new major versions of {ecosystem}: packages"
    return ""


def first_problem(first: Table) -> str:
    wrong = [name for name, value in first.items() if type(value) is not type(FIRST_FIELDS.get(name))]
    lists = [value for value in first.values() if isinstance(value, list)]
    if not all(isinstance(each, str) for value in lists for each in value):
        wrong.append("a list")
    problems = [f"{name} is unknown or of the wrong type" for name in wrong]
    return "; ".join(problems + [f"{name} is missing" for name in ("by", "link", "versions") if not first.get(name)])


def is_wider(decision: Table, first: Table) -> bool:
    """Whether it is approved for places the first yes wasn't for."""
    known = first.get("folders")
    if not known:
        return False  # that yes was for everywhere
    places = folders(decision)
    return not places or not all(is_in(place, known) for place in places)


def folders(decision: Table) -> list[str]:
    """Where a decision holds; empty for everywhere."""
    only = decision.get("only", {})
    limits = [only.get(spec) if isinstance(only, dict) else None for spec in decision.get("versions", [])]
    if not all(map(is_list_of_places, limits)):
        return []
    return sorted({place for places in limits for place in places or []})


def is_known_major(spec: str, approved: list[str]) -> bool:
    """Whether a range stays within the major versions of one approved before. False when we can't tell."""
    if spec in approved:
        return True
    ours = majors(spec)
    theirs = [each for each in map(majors, approved) if each]
    return bool(ours) and any(low <= ours[0] and ours[1] <= high for low, high in theirs)


def majors(spec: str) -> tuple[int, int] | None:
    """'>=1.5 <3' -> (1, 2), the first and the last major version of a range. None when it is open or can't be read."""
    lows, highs = [], []
    for operator, bound in bounds(spec) or []:
        parts = number(bound)
        if not parts:
            return None
        major = (*parts[0], 0)[0]
        if operator in (">", ">=", "=", "=="):
            lows.append(major)
        if operator in ("<", "<=", "=", "=="):
            is_before = operator == "<" and len(parts[0]) < 2 and not parts[1]  # < 3.0 has nothing of 3
            highs.append(major - is_before)
    return (max(lows), min(highs)) if lows and highs else None


def note_first_yes(decision: Table) -> None:
    said = decision | {"folders": folders(decision)}
    decision["first"] = {name: said[name] for name in FIRST_FIELDS if said.get(name)}


def keep_first_yes(key: str, decision: Table, config: Table) -> None:
    """Notes the approver's yes of an older depbook before a change forgets it."""
    wanted = config["approvers"].get(key.split("/")[0])
    if not wanted or decision.get("status") != "approved" or not is_yes_of(wanted, decision):
        return
    first = decision.get("first")
    # The same yes was noted already, and what it was for may have been narrowed since
    if not isinstance(first, dict) or any(first.get(name) != decision.get(name) for name in ("by", "link", "date")):
        note_first_yes(decision)


def lint_approved(project: Path, key: str, config: Table) -> list[str]:
    """What an approval needs beside its own file."""
    try:
        decision, why = split_entry(entry(project / "decisions", key))
        if decision.get("status") != "approved":
            return []
        problems = [approver_problem(key, decision, config)]
        if config["require_origin"] and not decision.get("added"):
            problems.append("approved, but nobody wrote down who brought it in: origin")
        copy = entry(project / "book", key)
        if not copy.exists():
            return [*filter(None, problems), "approved, but the project has no facts on it. sync, or add them"]
        facts, text = split_entry(copy)
    except DepbookError:
        return []  # said above
    problems = [each for each in problems if each]
    problems += [
        f"approved with a TODO or FIXME left in {where}"
        for where, each in (("its decision", why), ("its facts", text))
        if re.search(UNFINISHED, each)
    ]
    return problems + ([] if facts.get("license") else ["approved without a license in its facts"])


# --- Commands that change a package


def add(options: argparse.Namespace) -> int:
    """Starts a decision as proposed, and a facts entry unless a source has one."""
    key, version = parse_release(options.package)
    project = find_project()
    path = entry(project / "decisions", key)
    before, body = split_entry(path) if path.exists() else ({}, "")
    if before and before.get("status") != ACCEPTED_ONLY:
        raise DepbookError(f"{path} exists. Change it with propose, set, approve, reject, accept, remind or early")
    decision = {
        "versions": options.versions or [version],
        "scope": options.scope,
        "status": "proposed",
        "date": today(),
    }
    why = options.why or "TODO: why we use it, why these versions, how its advisories reach us. The ticket."
    write_entry(path, before | decision, f"{body.rstrip()}\n\n{why}\n" if body.strip() else f"{why}\n")
    options.result |= {"package": written(key), "decision": before | decision}
    print(f"wrote {path}")
    whose, facts = find_facts(project, load_config(project), key)
    if facts:
        print(f"Facts: already known, from {whose}. sync copies them here")
        return OK
    # No checked date: stale lists it until someone has looked the facts up
    copy = entry(project / "book", key)
    write_entry(
        copy,
        {"repository": "", "registry": "", "feeds": [], "publisher": "", "license": "", "reviewed": version},
        "TODO: public facts only: age, maintainers, downloads, what it pulls in, provenance, advisories.\n",
    )
    print(f"wrote {copy}")
    return OK


def suggest(options: argparse.Namespace) -> int:
    """Finds what the project uses without a decision, and who has facts on it. Reads other projects' facts only."""
    project = find_project()
    config = load_config(project)
    if not config["group"]:
        print("This project has no group, so only public projects are asked: config group=work, or personal")
    wanted = wanted_facts(project, config, options.packages)
    unknown, known = [], []
    for key, versions in sorted(wanted.items()):
        whose, path = newest_facts(project, config, key)
        if not path:
            unknown.append(key)
            continue
        facts = header(path)
        reviewed = facts.get("reviewed", "")
        known.append({"package": written(key), "in_use": versions, "from": whose, "facts": facts})
        print(
            f"{key}: facts from {whose}, {facts.get('license') or 'no license'}, reviewed {reviewed or 'no version'}, "
            f"checked {facts.get('checked', 'never')}"
        )
        if versions and reviewed not in versions:
            print(f"    here it is {' and '.join(versions)}: look at what changed since")
        if options.copy:
            copy_proposal(project, key, versions, path)
    if wanted.keys() - set(unknown) and not options.copy:
        print("To propose these with their facts: suggest --copy. That approves nothing")
    if unknown:
        print(f"Nobody has facts on: {', '.join(unknown)}")
    if not wanted:
        print("Everything the project's files name has a decision")
    options.result |= {"known": known, "unknown": [written(key) for key in unknown]}
    for folder, group in unwatched(project, config):
        print(f"Not asked: {folder}, group {group}. To ask it too: repos add {folder}")
    return OK


def wanted_facts(project: Path, config: Table, packages: list[str]) -> dict[str, list[str]]:
    """{key: [version]} of the packages given, else of all that the files name and nobody decided on."""
    if packages:
        named = [parse_package(package) for package in packages]
        return {key: [version] if version else [] for key, version in named}
    usage, decisions, wanted = read_usage(project, config), load_decisions(project), {}
    for each in usage.declared:
        if decisions.get(decided_in(decisions, each.key), {}).get("status", ACCEPTED_ONLY) != ACCEPTED_ONLY:
            continue
        found = wanted.setdefault(each.key, [])
        found += [
            version for version in (each.label, *sorted(usage.versions_of(each))) if version and version not in found
        ]
    return wanted


def newest_facts(project: Path, config: Table, key: str) -> tuple[str, Path] | tuple[None, None]:
    """(whose, path) of the facts checked last, this project's own among them; (None, None) when nobody has any."""
    folders = [("this project", project / "book"), *sources(project, config)]
    having = [(name, entry(folder, key)) for name, folder in folders if entry(folder, key).exists()]
    return max(having, default=(None, None), key=lambda each: checked_on(each[1]))


def copy_proposal(project: Path, key: str, versions: list[str], path: Path) -> None:
    decision, copy = entry(project / "decisions", key), entry(project / "book", key)
    if decision.exists():
        print("    has a decision here already: take replaces its facts")
        return
    if not versions:
        print("    not copied: the files don't say its version. add it with the one you use")
        return
    write_entry(
        decision,
        {"versions": versions, "scope": "build", "status": "proposed", "date": today()},
        "TODO: why we use it, why these versions, how its advisories reach us. The ticket.\n",
    )
    print(f"    wrote {decision}")
    if not copy.exists():
        write(copy, read(path))
        write_state(project, read_state(project) | {key: digest(read(copy))})
        print(f"    wrote {copy}")


def unwatched(project: Path, config: Table) -> list[tuple[Path, str]]:
    """[(folder, group)] of projects next to the known ones that this one could read, but that aren't on the list."""
    known = {folder.resolve() for folder in load_repos().values()} | {project.parent.resolve()}
    found = []
    for path in sorted({path for folder in known for path in folder.parent.glob("*/.depbook")}):
        if not path.is_dir() or path.resolve() == home().resolve() or path.parent.resolve() in known:
            continue
        try:
            theirs = load_config(path)
        except DepbookError:
            continue  # its own commands say what is wrong with it
        if theirs["public"] or (config["group"] and theirs["group"] == config["group"]):
            found.append((path.parent, theirs["group"] or "not set"))
    return found


def change_decision(options: argparse.Namespace, change: Callable[[Table], object]) -> int:
    """Applies change to the decision's header, adds the text it returns below, and prints the new header."""
    key, _ = parse_package(options.package)
    path = entry(find_project() / "decisions", key)
    if not path.exists():
        owner = decided_in(load_decisions(find_project()), key)
        if owner != key:
            raise DepbookError(f"{owner} covers {key}. Change that, or start a decision of its own with add")
        raise DepbookError(f"This project has no decision on {key}. Start one with add")
    decision, body = split_entry(path)
    config = load_config(find_project())
    keep_first_yes(key, decision, config)
    text = change(decision)
    write_entry(path, decision, f"{body.rstrip()}\n\n{text}\n".lstrip() if text else body)
    options.result |= {"package": written(key), "decision": decision}
    print(f"{key}\n{dump_toml(decision)}", end="")
    return OK


def approve(options: argparse.Namespace) -> int:
    said = {name: value for name, value in (("by", options.by), ("link", options.link)) if value}
    key, _ = parse_package(options.package)
    config = load_config(find_project())

    def change(decision: Table) -> str:
        pending = decision.pop("pending", {})
        versions = options.versions or [*dict.fromkeys(decision.get("versions", []) + pending.get("versions", []))]
        if not versions:
            raise DepbookError("Which versions? Give --versions")
        forget_yes(decision)
        added = set(pending.get("versions", [])) - set(decision.get("versions", []))
        if pending.get("in") and added & {*versions}:
            decision["only"] = decision.get("only", {}) | {spec: pending["in"] for spec in versions if spec in added}
        decision.update(versions=versions, status="approved", date=today(), **said)
        decision.setdefault("scope", "build")
        forget_limits(decision)
        problem = approver_problem(key, decision, config)
        if problem:
            raise DepbookError(f"Not approved: {problem}")
        if is_yes_of(config["approvers"].get(key.split("/")[0], ""), decision):
            note_first_yes(decision)
        return options.why or pending.get("why", "")

    return change_decision(options, change)


def propose(options: argparse.Namespace) -> int:
    """Other versions beside those approved, which stay approved meanwhile."""
    key, version = parse_release(options.package)
    places = {"in": parse_places(options.places)} if options.places else {}

    def change(decision: Table) -> None:
        if decision.get("status") != "approved":
            raise DepbookError(f"Nothing is approved for {written(key)} yet: set {written(key)} versions=... instead")
        versions = options.versions or [version]
        if set(versions) <= set(decision.get("versions", [])):
            raise DepbookError(f"Approved already: {' or '.join(versions)}")
        decision["pending"] = {"versions": versions, "date": today(), "why": options.why} | places

    return change_decision(options, change)


def forget_yes(decision: Table) -> None:
    """Whoever said yes said it to what was here before."""
    for name in ("by", "link"):
        decision.pop(name, None)


def ask_again(decision: Table) -> None:
    if decision.get("status") == "approved":
        forget_yes(decision)
        decision["status"] = "proposed"


def forget_limits(decision: Table) -> None:
    """A range that is gone takes its limit along, or it would come back with the range."""
    for spec in decision.get("only", {}).keys() - set(decision["versions"]):
        del decision["only"][spec]


def limit(options: argparse.Namespace) -> int:
    places = parse_places(options.places)

    def change(decision: Table) -> None:
        table = decision.setdefault("only", {})
        if options.drop:
            drop(table, options.versions)
            ask_again(decision)  # it would hold everywhere
            return
        if options.versions not in decision.get("versions", []):
            raise DepbookError(
                f"Its versions are {' or '.join(decision.get('versions', []))}. Give one of them, as written. "
                "One that waits for a yes gets its folders with propose --in"
            )
        if not places:
            raise DepbookError("Only where? Give folders or files")
        if options.versions in table and not all(is_in(place, table[options.versions]) for place in places):
            ask_again(decision)  # nobody said yes to the other places
        table[options.versions] = places

    return change_decision(options, change)


def pin(options: argparse.Namespace) -> int:
    file = options.file if options.drop else parse_places([options.file])[0]
    said = {"version": options.version} if options.version else {}
    if options.compare and options.text:
        raise DepbookError("Only a whole file can be compared: leave the text out")
    if options.compare and not options.drop:
        found = compare_file(options.package, options.version, file)
        print_comparison(found)
        if not found["version"]:
            raise DepbookError("Not pinned, as nobody could compare it. Pin it without --compare")
        said = {"version": found["version"], "compared": f"{found['verdict']}, {today()}"}

    def change(decision: Table) -> None:
        table = decision.setdefault("pinned", {})
        if options.drop:
            drop(table, file)
            return
        terms = pin_terms(find_project().parent, file, options.text)
        before = table.get(file, terms)
        if any(before.get(name) != terms.get(name) for name in ("sha256", "text")):
            ask_again(decision)  # another content than the user said yes to
            before = {}
        table[file] = before | terms | said

    return change_decision(options, change)


def pin_terms(root: Path, file: str, text: str | None) -> Table:
    terms = {"text": text} if text else {"sha256": file_digest(root / file)}
    problem = pin_problem(root, file, terms)
    if problem:
        raise DepbookError(problem)
    if not text and (root / file).is_symlink():  # so that it also shows when the file behind the link changes
        print(f"{file} is a link: pinned is the content of the file it points to")
    return terms


def origin(options: argparse.Namespace) -> int:
    """Only the first and the last: git has those between."""
    if options.from_git:
        return origin_in_git(options)
    if not options.by or not options.why:
        raise DepbookError("Say with --by who it was, and with --why the reason. Or ask git: --from-git <file>")
    known = {
        "by": options.by,
        "date": parse_day(options.date),
        "from": options.old,
        "to": options.new,
        "link": options.link,
        "why": options.why,
    }
    terms = {name: value for name, value in known.items() if value}
    return change_decision(options, lambda decision: decision.update({options.event: terms}))


def origin_in_git(options: argparse.Namespace) -> int:
    """Who added a file or last changed it, by git, through renames and copies. Writes nothing: git doesn't know why."""
    key, _ = parse_package(options.package)
    root, file = find_project().parent, parse_places([options.from_git])[0]
    steps = git_history(root, file)
    options.result |= {"package": written(key), "file": file, "steps": steps}
    if not steps:
        print(f"git doesn't know {file}")
        return UNSURE
    for step in steps:
        print(
            harmless_text(
                f"{step['date']} {step['commit'][:12]} {step['by']}: {step['what']} {step['path']} ({step['subject']})"
            )
        )
    changes = [step for step in steps if step["what"] in ("added", "changed")]  # not who only moved or copied it
    if not changes:
        print("Nobody there added it: look further back by hand")
        return UNSURE
    found = changes[-1] if options.event == "added" else changes[0]
    if options.event == "added" and found["what"] != "added":
        print("The commit that added it isn't there: look further back by hand")
        return UNSURE
    options.result["proposed"] = found
    by = shlex.quote(harmless_text(found["by"]))
    print(
        f"Whoever knows the reason: origin {written(key)} {options.event} --by {by} --date {found['date']} --link {found['commit']} --why ..."
    )
    if git(root, "rev-parse", "--is-shallow-repository").strip() == "true":
        print("UNSURE This clone has only the last commits, so somebody else may have added it: git fetch --unshallow")
        return UNSURE
    return OK


def git(root: Path, *arguments: str) -> str:
    try:
        # quotePath: names as they are
        command = ["git", "-C", str(root), "-c", "core.quotePath=false", "--no-pager", *arguments]
        done = subprocess.run(command, capture_output=True, timeout=300, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise DepbookError(f"Can't ask git: {error}") from error
    if done.returncode:
        raise DepbookError(f"git: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout.decode("utf-8", "replace")


def git_history(root: Path, file: str) -> list[Table]:
    """The commits that touched the file, the latest first."""
    layout = "--format=%x1e%H%x1f%an%x1f%as%x1f%s"
    look = ("--follow", "--find-renames", "--find-copies-harder", "--no-ext-diff", "--no-textconv", "--name-status")
    steps = []
    for record in git(root, "log", *look, layout, "--", file).split("\x1e")[1:]:
        about, _, changed = record.partition("\n")
        commit, by, date, subject = about.split("\x1f", 3)
        parts = changed.strip().split("\n")[0].split("\t")
        kind = {"A": "added", "R": "moved", "C": "copied"}.get(parts[0][:1], "changed")
        path = f"{parts[1]} to {parts[2]}" if len(parts) > 2 else parts[-1]
        steps.append({"commit": commit, "by": by, "date": date, "what": kind, "path": path, "subject": subject})
    return steps


def reject(options: argparse.Namespace) -> int:
    """Only the versions that wait for a yes when there are any, else the package."""

    def change(decision: Table) -> str:
        pending = decision.pop("pending", None)
        if pending:
            return f"**Rejected {today()}, {' or '.join(pending['versions'])}:** {options.why}"
        forget_yes(decision)
        decision.pop("first", None)  # after a no, the approver decides again
        decision.update(status="rejected", date=today())
        return f"**Rejected {today()}:** {options.why}"

    return change_decision(options, change)


def accept(options: argparse.Namespace) -> int:
    names = [options.advisory, *(options.also or [])]

    def change(decision: Table) -> None:
        table = decision.setdefault("accepted", {})
        if options.drop:
            for name in names:
                drop(table, name)
            return
        if not options.reason:
            raise DepbookError("Say why it doesn't count for us")
        until = {"until": parse_day(options.until)} if options.until else {}
        versions = {"versions": options.versions} if options.versions else {}
        places = {"in": parse_places(options.places)} if options.places else {}
        table.update({name: until | versions | places | {"reason": options.reason} for name in names})

    project, (key, _) = find_project(), parse_package(options.package)
    if decided_in(load_decisions(project), key) in load_decisions(project) or options.drop:
        return change_decision(options, change)
    decision = {"status": ACCEPTED_ONLY, "date": today()}  # it approves nothing
    change(decision)
    write_entry(entry(project / "decisions", key), decision, "")
    options.result |= {"package": written(key), "decision": decision}
    print(f"{key}\n{dump_toml(decision)}", end="")
    return OK


def remind(options: argparse.Namespace) -> int:
    day = str(parse_day(options.day))

    def change(decision: Table) -> None:
        table = decision.setdefault("remind", {})
        if options.drop:
            drop(table, day)
            return
        if not options.text:
            raise DepbookError("Remind of what?")
        table[day] = f"{table[day]}; {options.text}" if day in table else options.text

    return change_decision(options, change)


def early(options: argparse.Namespace) -> int:
    _, version = parse_release(options.package)

    def change(decision: Table) -> None:
        table = decision.setdefault("early", {})
        if options.drop:
            drop(table, version)
            return
        if not options.reason:
            raise DepbookError("Say why it can't wait")
        table[version] = options.reason

    return change_decision(options, change)


def drop(table: Table, name: str) -> None:
    if name not in table:
        raise DepbookError(f"{name} isn't there. There are: {', '.join(table) or 'none'}")
    del table[name]


def set_fields(options: argparse.Namespace) -> int:
    values = parse_values(options.values, FACT_FIELDS | DECISION_FIELDS)
    facts = {name: value for name, value in values.items() if name in FACT_FIELDS}
    decided = {name: value for name, value in values.items() if name in DECISION_FIELDS}
    for name in decided.keys() & {"covers", "via"}:  # a package has no comma, unlike a range of versions
        decided[name] = [each.strip() for text in decided[name] for each in text.split(",") if each.strip()]
    key, _ = parse_package(options.package)
    copy = entry(find_project() / "book", key)
    if facts and not copy.exists():
        raise DepbookError(f"This project has no copy of the facts on {key}. Get one with sync, or start one with add")
    if decided.keys() & {"versions", "covers"}:  # more or other packages and versions are a new question
        decided |= {"status": "proposed", "date": today()}
    for problem in filter(None, map(pattern_problem, decided.get("covers", []))):
        raise DepbookError(f"covers {problem}")
    for parent in decided.get("via", []):
        parse_package(parent)
    if decided:

        def change(decision: Table) -> None:
            if "status" in decided:
                forget_yes(decision)
            decision.update(decided)
            forget_limits(decision)

        change_decision(options, change)
    if facts:
        known, text = split_entry(copy)
        write_entry(copy, known | facts, text)
        options.result |= {"package": written(key), "facts": known | facts}
        print(f"{key}\n{dump_toml(known | facts)}", end="")
    return OK


def remove(options: argparse.Namespace) -> int:
    """Forgets a package in this project. Other projects and the shared facts keep theirs."""
    key, _ = parse_package(options.package)
    project = find_project()
    files = [path for path in (entry(project / "decisions", key), entry(project / "book", key)) if path.exists()]
    if not files:
        raise DepbookError(f"{key} isn't in this project")
    for path in files:
        path.unlink()
        print(f"removed {path}")
    state = read_state(project)
    if state.pop(key, None):
        write_state(project, state)
    return OK


# --- Facts that registries and GitHub can tell

LOOKED_UP = "## Looked up"  # the heading of what facts writes, and replaces the next time


def look_up_facts(options: argparse.Namespace) -> int:
    """Writes what the sources say into the facts. Only numbers, dates and names of licenses: a stranger's text there
    would be read by an agent. It sets no checked date and no license: somebody still has to look."""
    project = find_project()
    config = load_config(project)
    if options.missing == bool(options.packages):
        raise DepbookError("Which packages? Name them, or give --missing")
    named = [(key, None) for key in unreviewed(project)] if options.missing else map(parse_package, options.packages)
    done, code = options.result.setdefault("packages", []), OK
    for key, version in named:
        copy = entry(project / "book", key)
        known = header(copy) if copy.exists() else {}
        version, asked = version or str(known.get("reviewed", "")), asked_as(key, known)
        problem = "" if known else "no facts here, add or sync it first"
        problem = problem or ("private here, so nobody was asked" if is_private(asked, config) else "")
        problem = problem or ("" if version else "no reviewed version, so give one")
        if problem:
            code = UNSURE
            done.append({"package": written(key), "version": version, "facts": [], "unanswered": [problem]})
            print(f"{key}: {problem}")
            continue
        lines, missed = write_facts(project, config, key, asked, version)
        done.append({"package": written(key), "version": version, "facts": lines, "unanswered": missed})
        print(
            "\n".join([f"{key}@{version}", *(f"  {line}" for line in lines), *(f"  UNSURE {each}" for each in missed)])
        )
        code = UNSURE if missed or not lines else code
    return code


def write_facts(project: Path, config: Table, key: str, asked: str, version: str) -> tuple[list[str], list[str]]:
    """What the sources say, now also in the package's facts, and what nobody answered."""
    copy = entry(project / "book", key)
    known, body = split_entry(copy)
    lines, missed, repository = gather_facts(asked, version, known, config)
    if repository and not known.get("repository"):
        known["repository"] = f"https://github.com/{repository}"
    rest = re.sub(rf"^{LOOKED_UP} .*?(?=^## |\Z)", "", body, flags=re.MULTILINE | re.DOTALL).rstrip()
    block = "\n".join([f"{LOOKED_UP} {today()}", "", *(f"- {harmless_text(line)}" for line in lines)])
    if lines:
        write_entry(copy, known, f"{rest}\n\n{block}\n".lstrip())
    return lines, missed


def gather_facts(key: str, version: str, facts: Table, config: Table) -> tuple[list[str], list[str], str]:
    """(facts, what nobody answered, the repository on GitHub)"""
    lines, missed = [], []

    def ask_for(what: str, question: Callable[[], typing.Any]) -> typing.Any:
        try:
            return question()
        except ODD as error:
            missed.append(f"{what}: no answer ({error})")
            return None

    ecosystem = key.split("/")[0]
    readers = {"npm": npm_facts, "pypi": pypi_facts, "maven": maven_facts}
    if ecosystem in readers:
        lines += ask_for("registry", lambda: readers[ecosystem](key.split("/", 1)[1], version, config)) or []
    if ecosystem == "npm":
        name = urllib.parse.quote(name_of(key), safe="@/")
        address = f"https://api.npmjs.org/downloads/point/last-week/{name}"
        count = ask_for("downloads", lambda: int(fetch(address)[0]["downloads"]))
        lines += [f"downloads in the last week: {count:,}"] if count is not None else []
    if ecosystem == "github":
        date = ask_for("release", lambda: github_date("/".join(key.split("/")[1:3]), version))
        lines += [f"{version} released: {date.date()}"] if date else []
    repository = next(iter(feeds_of(key, {"repository": facts.get("repository", "")})[0]), "")
    repository = repository or ask_for("repository", lambda: repository_of(key, version, config)) or ""
    if repository:
        lines += ask_for(f"github.com/{repository}", lambda: github_facts(repository)) or []
    return lines, missed, repository


def day_of(text: str | None) -> str:
    found = moment(text)
    return str(found.date()) if found else "unknown"


def license_named(stated: typing.Any) -> str:
    """Only what looks like a license's name."""
    return stated if isinstance(stated, str) and re.fullmatch(r"[\w .()+,/-]{1,80}", stated) else "not named clearly"


def npm_facts(name: str, version: str, _: Table) -> list[str]:
    package = fetch(f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}")[0]
    times, ours = package["time"], package["versions"][version]
    latest = package["dist-tags"]["latest"]
    return [
        f"first release: {day_of(times.get('created'))}, versions: {len(package['versions'])}",
        f"{version} released: {day_of(times.get(version))}; latest: {latest}, {day_of(times.get(latest))}",
        f"maintainers on npm: {len(package.get('maintainers', []))}",
        f"license by its package.json: {license_named(ours.get('license'))}. Read the file itself",
        f"provenance: {'yes' if ours.get('dist', {}).get('attestations') else 'no'}; "
        f"install script: {'yes, read it' if npm_install_script(ours) else 'no'}; "
        f"deprecated: {'yes' if ours.get('deprecated') else 'no'}",
    ]


def pypi_facts(name: str, version: str, _: Table) -> list[str]:
    release = fetch(f"https://pypi.org/pypi/{name}/{urllib.parse.quote(version, safe='')}/json")[0]
    project = fetch(f"https://pypi.org/simple/{name}/")[0]
    files, days = {}, {}
    for file in project["files"]:
        number_there = version_in_file(file["filename"])
        files.setdefault(number_there, []).append(file)
        days[number_there] = min(days.get(number_there, "9999"), file.get("upload-time") or "9999")
    ours, latest = files.get(version, []), max(days, key=lambda each: days[each])
    info = release["info"]
    return [
        f"first release: {day_of(min(days.values()))}, versions: {len(days)}",
        f"{version} released: {day_of(max(file['upload_time_iso_8601'] for file in release['urls']))}; "
        f"last upload: {latest}, {day_of(days[latest])}",
        f"license by its metadata: {license_named(info.get('license_expression') or info.get('license'))}. "
        "Read the file itself",
        f"provenance: {'yes' if ours and all(file.get('provenance') for file in ours) else 'no'}; "
        f"wheel: {'yes' if has_wheel(ours) else 'no, installing runs its build'}; "
        f"yanked: {'yes' if info.get('yanked') else 'no'}",
        "downloads: PyPI doesn't tell",
    ]


def maven_facts(name: str, version: str, config: Table) -> list[str]:
    group, artifact = name.split("/")
    problem: Exception = DepbookError("no repository is set")
    for url in config["maven_urls"]:
        base = f"{url.rstrip('/')}/{group.replace('.', '/')}/{artifact}"
        try:
            listed = xml.etree.ElementTree.fromstring(fetch(f"{base}/maven-metadata.xml", text=True)[0])
        except (OSError, xml.etree.ElementTree.ParseError) as error:
            problem = error
            continue
        versions = [each.text or "" for each in listed.findall("versioning/versions/version")]
        latest = listed.findtext("versioning/release") or versions[-1]

        def released(each: str, urls: tuple[str, ...] = (url,)) -> str:
            date = maven_date(pom_path(name, each), [*urls])
            return str(date.date()) if date else "unknown"

        try:
            fetch(f"{url.rstrip('/')}/{pom_path(name, version)}.asc", head=True)
            signed = "yes"
        except OSError as error:
            if not is_missing(error):
                raise
            signed = "no"
        return [
            f"first release: {versions[0]}, {released(versions[0])}, versions: {len(versions)}",
            f"{version} released: {released(version)}; latest: {latest}, {released(latest)}",
            f"signed: {signed}, by whom nobody checked",
            "downloads: Maven repositories don't tell",
        ]
    raise OSError(problem)


def github_facts(repository: str) -> list[str]:
    answer = fetch(f"{GITHUB_API}repos/{repository}")[0]
    people, headers = fetch(f"{GITHUB_API}repos/{repository}/contributors?per_page=1&anon=1")
    last = re.search(r'[?&]page=(\d+)[^>]*>; rel="last"', headers.get("Link") or "")
    license_there = license_named((answer.get("license") or {}).get("spdx_id"))
    return [
        f"github.com/{repository}: {answer['stargazers_count']:,} stars, "
        f"contributors: {last[1] if last else len(people)}, since {day_of(answer.get('created_at'))}",
        f"last push: {day_of(answer.get('pushed_at'))}; archived: {'yes' if answer.get('archived') else 'no'}; "
        f"license by GitHub: {license_there}",
    ]


# --- Many decisions at once

APPLY_FIELDS = {
    "package": "",
    "versions": [],
    "scope": "",
    "why": "",
    "min_age_days": 0,
    "covers": [],
    "via": [],
    "facts": {},  # FACT_FIELDS
    "pinned": [],  # tables of file, and text or version
    "only": {},  # a range -> folders
    "accepted": [],  # tables of ids, reason, and until, versions or in
    "added": {},  # ORIGIN_FIELDS
}


def apply(options: argparse.Namespace) -> int:
    """Proposes all packages of a TOML file, or none of them, and prints what somebody needs for a yes."""
    project = find_project()
    config = load_config(project)
    try:
        given = load_toml(Path(options.file))
    except OSError as error:
        raise DepbookError(f"Can't read {options.file}: {error}") from error
    items = given.get("package")
    if given.keys() != {"package"} or not isinstance(items, list) or not all(isinstance(each, dict) for each in items):
        raise DepbookError(f"{options.file}: write one [[package]] table for each package, and nothing else")
    files: dict[Path, str] = {}
    problems, planned = [], []
    for place, item in enumerate(items, 1):
        name = item.get("package", f"package {place}")
        try:
            release, theirs = plan_package(item, project, config)
        except DepbookError as error:
            problems.append(f"{name}: {error}")
            continue
        if release[0] in [key for key, _ in planned]:
            problems.append(f"{name}: is there twice")
        planned.append(release)
        files |= theirs
    options.result |= {"problems": problems, "written": [], "packages": []}
    if problems:
        print("\n".join(problems))
        print("Nothing was written")
        return UNSURE
    if options.dry_run:
        print(f"{len(planned)} packages are in order. Nothing was written")
        return OK
    write_all(files)
    options.result["written"] = sorted(path.relative_to(project).as_posix() for path in files)
    print(f"Proposed {len(planned)} packages. Nothing is approved yet")
    lines, code = look_at_proposed(project, config, planned, options.result)
    print("\n".join(["", *lines]))
    return code


def plan_package(item: Table, project: Path, config: Table) -> tuple[Keyed, dict[Path, str]]:
    """The package, and what its files will hold. Raises what is wrong with it."""
    wrong = [name for name, value in item.items() if type(value) is not type(APPLY_FIELDS.get(name))]
    if wrong:
        raise DepbookError(f"{', '.join(wrong)}: unknown or of the wrong type. Known: {', '.join(APPLY_FIELDS)}")
    if not item.get("package") or not item.get("why"):
        raise DepbookError("needs package and why")
    key, version = parse_release(item["package"])
    path, copy = entry(project / "decisions", key), entry(project / "book", key)
    before, body = split_entry(path) if path.exists() else ({}, "")
    if before and before.get("status") != ACCEPTED_ONLY:
        raise DepbookError("has a decision already. Change it with propose, set, pin or accept")
    decision: Table = before | {
        "versions": item.get("versions") or [version],
        "scope": item.get("scope") or "build",
        "status": "proposed",
        "date": today(),
    }
    decision |= {name: item[name] for name in ("min_age_days", "covers", "via") if item.get(name)}
    decision |= {
        name: value
        for name, value in (
            ("only", {spec: parse_places(as_texts(places)) for spec, places in item.get("only", {}).items()}),
            ("pinned", dict(plan_pin(each, project.parent) for each in item.get("pinned", []))),
            ("accepted", before.get("accepted", {}) | plan_accepted(item.get("accepted", []))),
            ("added", {"date": today()} | item["added"] if item.get("added") else {}),
        )
        if value
    }
    problems = lint_decision(decision)
    if decision.get("added") and not (decision["added"].get("by") and decision["added"].get("why")):
        problems.append("added: needs by and why")
    whose, known = find_facts(project, config, key)
    facts, text = split_entry(known) if known else ({"reviewed": version}, "")
    for name, value in item.get("facts", {}).items():
        if type(value) is not type(FACT_FIELDS.get(name)):
            problems.append(f"facts: {name} is unknown or of the wrong type. Known: {', '.join(FACT_FIELDS)}")
    facts = facts | item.get("facts", {})
    if not problems:
        problems += lint_facts(facts, config, key)
    if problems:
        raise DepbookError("; ".join(problems))
    text = text or "TODO: public facts only: what it pulls in, and what its advisories let an attacker do.\n"
    files = {
        path: f"+++\n{dump_toml(decision)}+++\n{body.rstrip()}\n\n{item['why']}\n".replace("+++\n\n\n", "+++\n"),
        copy: f"+++\n{dump_toml(facts)}+++\n{text}",
    }
    return (key, version), files


def as_texts(values: typing.Any) -> list[str]:
    if not isinstance(values, list) or not all(isinstance(each, str) for each in values):
        raise DepbookError(f"Not a list of texts: {values}")
    return values


def plan_pin(pin: typing.Any, root: Path) -> tuple[str, Table]:
    if not isinstance(pin, dict) or not pin.get("file") or not {"file", "text", "version"}.issuperset(pin):
        raise DepbookError("pinned: takes tables of file, and text or version")
    if not all(isinstance(value, str) for value in pin.values()):
        raise DepbookError("pinned: file, text and version are texts")
    file = parse_places([pin["file"]])[0]
    return file, pin_terms(root, file, pin.get("text")) | ({"version": pin["version"]} if pin.get("version") else {})


def plan_accepted(accepted: list[typing.Any]) -> Table:
    table = {}
    for terms in accepted:
        if not isinstance(terms, dict) or not {"ids", "reason", "until", "versions", "in"}.issuperset(terms):
            raise DepbookError("accepted: takes tables of ids, reason, until, versions and in")
        places = {"in": parse_places(as_texts(terms["in"]))} if terms.get("in") else {}
        rest = {name: value for name, value in terms.items() if name != "ids"} | places
        if not as_texts(terms.get("ids")):
            raise DepbookError("accepted: needs ids")
        table |= dict.fromkeys(terms["ids"], rest)
    return table


def write_all(files: dict[Path, str]) -> None:
    """Every file, or as before when one can't be written."""
    before = {path: path.read_bytes() if path.exists() else None for path in files}
    try:
        for path, text in files.items():
            write(path, text)
    except BaseException:
        for path, content in before.items():
            if content is not None:
                path.write_bytes(content)
            else:
                path.unlink(missing_ok=True)
        raise


def look_at_proposed(project: Path, config: Table, planned: list[Keyed], result: Table) -> tuple[list[str], int]:
    """A table with what the sources say on each, and the exit code of the worst."""
    columns = {
        "Released": r"released: ([\d-]+)",
        "Latest": r"(?:latest|last upload): ([^,]+)",
        "License": r"license by [^:]+: (.+?)(?:\. Read|$)",
        "Maintainers": r"maintainers on npm: (\d+)",
        "Contributors": r"contributors: (\d+)",
        "Stars": r"([\d,]+) stars",
        "Downloads a week": r"downloads in the last week: ([\d,]+)",
    }
    lines = [f"| Package | {' | '.join(columns)} | Old enough | Advisories |", f"|{' --- |' * (len(columns) + 3)}"]
    decisions, verdicts, notes = load_decisions(project), {OK}, []
    for key, version in planned:
        facts = facts_for(project, config, decisions, key)
        asked = asked_as(key, facts)
        if is_private(key, config) or is_private(asked, config):
            verdicts.add(UNSURE)
            notes.append(f"UNSURE {written(key)} is private here, so nobody was asked")
            continue
        told, missed = write_facts(project, config, key, asked, version)
        said = "\n".join(told)
        cells = [match[1] if (match := re.search(pattern, said)) else "?" for pattern in columns.values()]
        answer = look_up_advisories(asked, version, facts, config, decisions[key])
        counting = [each["id"] for each in answer.data["advisories"] if each["counts"]]
        verdicts.add(verdict_of(answer.problems))
        missed += [gap["text"] for gap in answer.data["unanswered"]]
        age = "?"
        if cells[0] != "?":
            released = datetime.datetime.fromisoformat(f"{cells[0]}T00:00:00+00:00")
            wait = waiting_time(asked, version, decisions[key], config, days_since(released))[0]
            day = released.date() + datetime.timedelta(wait)
            age = "yes" if days_since(released) >= wait else f"on {day}"
        verdicts.add(OK if age == "yes" else UNSURE if age == "?" else NO)
        open_ones = ", ".join(counting) or ("none open" if answer.data["asked"] else "nobody could answer")
        row = [written(key, version), *cells, age, open_ones]
        lines.append(f"| {' | '.join(harmless_text(each).replace('|', '/') for each in row)} |")
        notes += [f"UNSURE {written(key)}: {each}" for each in missed]
        result["packages"].append(
            dict(zip(("package", *(name.lower().replace(" ", "_") for name in columns)), [row[0], *cells], strict=True))
            | {"old_enough": age, "open": counting, "unanswered": missed}
        )
        verdicts.add(UNSURE if missed else OK)
    return [*lines, *map(harmless_text, notes)], worst(verdicts)


# --- Commands on sharing


def sync(options: argparse.Namespace) -> int:
    """Two-way with the group's shared facts, if the home folder has them. From other projects it only takes, and only
    what was checked later than ours; nothing is written to them. Decisions are read only for their names."""
    project = find_project()
    config = load_config(project)
    group_of(config)
    book, shared = project / "book", shared_book(config)
    others = [source for source in sources(project, config) if source[1] != shared]
    state = read_state(project)
    conflicts, done = 0, []
    options.result["entries"] = done
    for key in sorted({*keys(book), *keys(project / "decisions")}):
        here, there = entry(book, key), entry(shared, key) if shared else None
        ours = read(here) if here.exists() else None
        theirs = read(there) if there and there.exists() else None
        action, result, whose = "", ours, "shared"
        if shared and ours != theirs:
            action = direction(ours, theirs, state.get(key))
            result = theirs if action == "pull" else ours
        found = [
            (checked_on(entry(folder, key)), name, read(entry(folder, key)))
            for name, folder in others
            if entry(folder, key).exists()
        ]
        newest = max(found, default=None, key=lambda each: each[0])
        if newest and action != "CONFLICT" and newest[2] != result:
            if result is None:
                action, result, whose = "copy", newest[2], newest[1]
            elif newest[0] > (checked_on(there) if there and result != ours else checked_on(here)):
                # Ours may be replaced only if it came from a source and hasn't changed since
                known = result == theirs or digest(result) == state.get(key)
                action, whose = "pull" if known else "CONFLICT", newest[1]
                result = newest[2] if known else result
        done.append(
            {"package": written(key), "action": "missing" if result is None else (action or "none").lower()}
            | {"with": whose if action else None}
        )
        if result is None:
            print(f"missing   {key}: decided here, but nobody has facts on it")
            continue
        if action:
            print(f"{action:<9} {key}{' to' if action == 'push' else ':' if action == 'CONFLICT' else ' from'} {whose}")
        if action == "CONFLICT":
            conflicts += 1
            continue
        if shared or result in [text for _, _, text in found]:
            state[key] = digest(result)
        if not options.dry_run:
            for path in filter(None, (here, there)):
                if not path.exists() or read(path) != result:
                    write(path, result)
    if not options.dry_run:
        write_state(project, state)
    if conflicts:
        print(
            f"{conflicts} changed here and there, or removed from the shared facts. Use take, or merge theirs into "
            "ours and: set <package> checked=today. To drop one: remove"
        )
        return NO
    return OK


def checked_on(path: Path) -> datetime.date:
    return header(path).get("checked") or datetime.date.min


def take(options: argparse.Namespace) -> int:
    """Replaces our facts with one source's, whatever changed here."""
    key, _ = parse_package(options.package)
    project = find_project()
    config = load_config(project)
    known = dict(sources(project, config))
    if options.source not in known or not entry(known[options.source], key).exists():
        having = [name for name, folder in known.items() if entry(folder, key).exists()]
        raise DepbookError(f"{options.source} has no {key} for this project. These do: {', '.join(having) or 'none'}")
    text = read(entry(known[options.source], key))
    for folder in filter(None, (project / "book", shared_book(config))):
        write(entry(folder, key), text)
    write_state(project, read_state(project) | {key: digest(text)})
    print(f"took {key} from {options.source}")
    return OK


def read_state(project: Path) -> dict[str, str]:
    """What each entry was at its last sync, so we can tell which side changed since."""
    path = project / "sync.json"
    return json.loads(read(path)) if path.exists() else {}


def write_state(project: Path, state: dict[str, str]) -> None:
    write(project / "sync.json", json.dumps(state, indent=2, sort_keys=True) + "\n")


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def direction(ours: str | None, theirs: str | None, last: str | None) -> str:
    if ours is None:
        return "pull"
    if theirs is None:
        return "CONFLICT" if last else "push"
    if digest(ours) == last:
        return "pull"
    if digest(theirs) == last:
        return "push"
    return "CONFLICT"


def repos(options: argparse.Namespace) -> int:
    project = nearest_project()
    readable = dict(sources(project, load_config(project)))
    print(f"In {repos_file()}:")
    options.result["repos"] = [
        {"name": name, "folder": folder, "exists": (folder / ".depbook").is_dir(), "read_here": name in readable}
        for name, folder in load_repos().items()
    ] + [
        {
            "name": f"shared {group}",
            "folder": home() / group,
            "exists": True,
            "read_here": f"shared {group}" in readable,
        }
        for group in shared_groups()
    ]
    for name, folder in load_repos().items():
        if not (folder / ".depbook").is_dir():
            print(f"{name}: {folder}, NO .depbook FOLDER")
            continue
        print(describe(name, folder / ".depbook", readable))
    for group in shared_groups():
        print(describe(f"shared {group}", home() / group, readable))
    return OK


def describe(name: str, folder: Path, readable: Iterable[str]) -> str:
    settings = load_config(folder)
    group = folder.name if name.startswith("shared ") else settings["group"]
    return (
        f"{name}: {folder}, group {group or 'NOT SET'}"
        f"{', public' if settings['public'] else ''}, {len(keys(folder / 'book'))} packages"
        f"{', read here' if name in readable else ''}"
    )


def repos_add(options: argparse.Namespace) -> int:
    folder = Path(options.folder).resolve()
    if not (folder / ".depbook").is_dir():
        raise DepbookError(f"{folder} has no .depbook folder: install depbook there first")
    known = load_repos()
    if known.get(folder.name, folder) != folder:
        raise DepbookError(f"{known[folder.name]} is already watched as {folder.name}")
    save_repos(known | {folder.name: folder})
    return repos(options)


def repos_remove(options: argparse.Namespace) -> int:
    known = load_repos()
    drop(known, options.name)
    save_repos(known)
    print(f"No longer watching {options.name}. Its files stay")
    return OK


def share(options: argparse.Namespace) -> int:
    """Makes ~/.depbook a folder with the group's shared facts. The list of projects moves into it."""
    if not re.fullmatch(r"\w[\w-]*", options.group):
        raise DepbookError("Give the group a plain name")
    if not home().is_dir():
        known = load_repos()
        home().unlink(missing_ok=True)
        home().mkdir(parents=True)
        save_repos(known)
    folder = home() / options.group
    (folder / "book").mkdir(parents=True, exist_ok=True)
    if options.public:
        write(folder / "config.toml", dump_toml(own_config(folder) | {"public": True}))
    print(f"{folder}{', public' if load_config(folder)['public'] else ''}")
    return OK


# --- Commands on the project's setup


def config_command(options: argparse.Namespace) -> int:
    project = find_project()
    if options.values:
        own = own_config(project) | parse_values(options.values, CONFIG)
        write(project / "config.toml", dump_toml(own))
    options.result["settings"] = load_config(project)
    print(dump_toml(load_config(project)), end="")
    return OK


def install(options: argparse.Namespace) -> int:
    """Copies this tool into a project and creates its .depbook folder."""
    root = Path(options.project).resolve()
    if not root.is_dir() or root == HERE:
        raise DepbookError(f"Not a project folder: {root}")
    copy_tool(tool_in(HERE), root / TOOL_FOLDER)
    project = root / ".depbook"
    project.mkdir(exist_ok=True)
    if options.group:
        write(project / "config.toml", dump_toml(own_config(project) | {"group": options.group}))
    if not load_config(project)["group"]:
        print("Next, in the project: config group=work, or personal")
    return OK


def update(options: argparse.Namespace) -> int:
    """Replaces this project's copy of the tool with GitHub's, or with a clone's. Nothing downloaded is run."""
    project = find_project()
    if options.clone:
        files, source = tool_in(Path(options.clone)), options.clone
    else:
        files, source = tool_on_github(load_config(project)["update_from"], options.ref)
    print(f"depbook from {source}")
    copy_tool(files, project.parent / TOOL_FOLDER)
    return OK


def tool_in(folder: Path) -> dict[str, str]:
    missing = [name for name in TOOL if not (folder / name).is_file()]
    if missing:
        raise DepbookError(f"Not a copy of depbook: {folder} has no {', '.join(missing)}")
    return {name: read(folder / name) for name in TOOL}


def tool_on_github(repository: str, ref: str) -> tuple[dict[str, str], str]:
    """Every file at one commit, so a push in between can't mix two versions."""
    base = f"{GITHUB_API}repos/{repository}"
    try:
        commit = fetch(f"{base}/commits/{urllib.parse.quote(ref, safe='')}")[0]["sha"]
        files = {name: fetch(f"{base}/contents/{name}?ref={commit}")[0]["content"] for name in TOOL}
    except (OSError, ValueError) as error:
        raise DepbookError(f"github.com/{repository} at {ref}: {error}. A private one needs GITHUB_TOKEN") from error
    decoded = {name: base64.b64decode(content).decode().replace("\r\n", "\n") for name, content in files.items()}
    return decoded, f"https://github.com/{repository}/tree/{commit}"


def copy_tool(files: dict[str, str], folder: Path) -> None:
    changed = [name for name, text in files.items() if not (folder / name).exists() or read(folder / name) != text]
    for name in changed:
        write(folder / name, files[name])
        print(f"wrote {folder / name}")
    print("Review the diff before you commit it" if changed else "Already up to date")


# --- The command line


def version_text() -> str:
    """Copies between two releases share a number, so also what git calls this very file."""
    script = read(Path(__file__)).encode()
    blob = hashlib.sha1(b"blob %d\0" % len(script) + script, usedforsecurity=False).hexdigest()
    return f"depbook {VERSION}, git blob {blob[:12]}"


def help_command(options: argparse.Namespace) -> int:
    build_parser().parse_args([*options.command, "--help"])  # prints and exits
    return OK


OUTPUTS = ("text", "json")
HELP_END = """
examples:
  depbook check npm:vite@7.3.8
  depbook add npm:vite@7.3.8 --versions "~7.3.8" --why "builds the web pages"
  depbook audit

exit codes: 0 fine, 1 no, 2 can't tell or a wrong command
one command: depbook help <command>
all the rest: SKILL.md beside this script, https://github.com/theaspect/depbook
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="depbook",
        usage="depbook <command> [options]",
        description="What you know about each dependency, and what this project decided about it.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=version_text())
    parser.add_argument("--output", choices=OUTPUTS, default="text", help="json is for a script, with every command")
    # argparse can't group commands, so the overview is written here
    commands = parser.add_subparsers(prog="depbook", metavar="command", help=argparse.SUPPRESS)
    overview: list[str] = []

    def section(title: str) -> None:
        overview.append(f"\n{title}:")

    def command(
        name: str, run: Callable[..., int], text: str, *positional: str, group: typing.Any = commands
    ) -> argparse.ArgumentParser:
        added = group.add_parser(name, help=text, description=text)
        if group is commands:
            overview.append(f"  {name:<11} {text}")
        added.set_defaults(run=run, command_name=name)
        added.add_argument("--output", choices=OUTPUTS, default=argparse.SUPPRESS, help="json is for a script")
        for argument in positional:
            added.add_argument(argument)
        return added

    section("look up")
    command("show", show, "print one package's decision and facts", "package")
    listing = command("list", list_entries, "one line per package")
    listing.add_argument("text", nargs="?", default="", help="only lines containing this")
    kinds = listing.add_mutually_exclusive_group()
    kinds.add_argument("--unreviewed", action="store_true", help="only what is approved without a trust analysis")
    kinds.add_argument("--accepted", action="store_true", help="the accepted advisories and warnings instead")
    checking = command(
        "check", check, "is this version approved, old enough, free of advisories and signs of a hijack", "package"
    )
    checking.add_argument("--in", dest="place", help="the folder or file that uses it")
    asking = command("advisories", advisories, "ask OSV and the projects' own feeds")
    asking.add_argument(
        "packages",
        nargs="*",
        help="npm:vite@7.3.8 ... (default: every reviewed version here), "
        "or with --used npm:vite, for it and all its entry covers",
    )
    asking.add_argument("--used", action="store_true", help="every version the project uses, with all it brings along")
    asking.add_argument("--in", dest="places", action="append", help="with --used: only what this folder or file names")
    asking.add_argument("--from", dest="file", help="every version in this list, one npm:vite@7.3.8 a line; - is stdin")
    asking.add_argument(
        "--gradle-cache", action="store_true", help="every version Gradle has downloaded on this machine"
    )
    asking.add_argument("--since", help="YYYY-MM-DD: only advisories published from that day on")
    asking.add_argument("--open", action="store_true", help="only what needs an answer, one line if nothing does")
    taking = command("newest", newest, "the newest version that is old enough and has no open advisory", "package")
    taking.add_argument("--versions", action="append", help="a range, repeatable: only within it")
    command("compare", compare, "is a copied file the published one, and of which version", "package", "file")
    command("stale", stale, "due reminders, old facts, waiting proposals, acceptances that ended or soon will")
    counting = command("stats", stats, "the whole project in numbers: direct, transitive, approved, open. Offline")
    counting.add_argument("--all", action="store_true", help="one line for each project this machine knows")

    section("check the whole project")
    auditing = command("audit", audit, "is everything the project uses approved")
    for each in (asking, auditing):
        running = each.add_mutually_exclusive_group()
        running.add_argument("--no-gradle", action="store_true", help="only read the files, run nothing")
        running.add_argument("--run-gradle", action="store_true", help="run Gradle even with unapproved plugins")
        each.add_argument("--offline", action="store_true", help="let Gradle use only what it has already downloaded")
    command("lint", lint, "are the files in order: headers, ranges, missing facts, secrets. Offline")

    section("decide")
    adding = command("add", add, "start a proposed decision and its facts", "package")
    adding.add_argument("--scope", choices=SCOPES, default="build")
    applying = command("apply", apply, "propose all packages of a TOML file, or none", "file")
    applying.add_argument("--dry-run", action="store_true", help="only check the file")
    suggesting = command("suggest", suggest, "who has facts on what this project uses without a decision")
    suggesting.add_argument("packages", nargs="*", help="npm:vite ... (default: all that the project's files name)")
    suggesting.add_argument("--copy", action="store_true", help="propose them here, with those facts")
    proposing = command("propose", propose, "another version, while the approved ones stay approved", "package")
    proposing.add_argument("--versions", action="append", help="a range, repeatable (default: that version)")
    proposing.add_argument("--why", required=True, help="text for the decision, once it is approved")
    proposing.add_argument("--in", dest="places", action="append", help="a folder or file, repeatable: only there")
    looking = command("facts", look_up_facts, "write what registries and GitHub say into the facts")
    looking.add_argument("packages", nargs="*", help="npm:vite@7.3.8 ... (without a version: the reviewed one)")
    looking.add_argument("--missing", action="store_true", help="every approved package without a trust analysis")
    approving = command("approve", approve, "record the user's yes", "package")
    for each in (adding, approving):
        each.add_argument("--versions", action="append", help="a range, repeatable (default for add: that version)")
        each.add_argument("--why", help="text for the decision")
    approving.add_argument("--by", help="who said yes")
    approving.add_argument("--link", help="where that is written")
    command("reject", reject, "record the user's no", "package", "why")
    accepting = command("accept", accept, "an advisory or a warning that doesn't count for us", "package", "advisory")
    accepting.add_argument("reason", nargs="?")
    accepting.add_argument("--also", action="append", help="one more advisory with the same reason, repeatable")
    accepting.add_argument("--until", help="YYYY-MM-DD, from when it counts again")
    accepting.add_argument("--versions", action="append", help="a range, repeatable: it counts again for any other")
    accepting.add_argument("--in", dest="places", action="append", help="a folder or file, repeatable: only there")
    limiting = command("limit", limit, "approve a range only for some folders or files", "package", "versions")
    limiting.add_argument("places", nargs="*")
    pinning = command("pin", pin, "tie a decision to a file: its content, or a text in it", "package", "file")
    pinning.add_argument("text", nargs="?", help="a version, digest or address (default: the whole file)")
    pinning.add_argument("--version", help="the version the file has, when the decision approves several")
    pinning.add_argument("--compare", action="store_true", help="find the published file first, and note the result")
    tracing = command("origin", origin, "who brought it in, or last changed its version", "package")
    tracing.add_argument("event", choices=("added", "updated"))
    tracing.add_argument("--by", help="who it was")
    tracing.add_argument("--why", help="the reason")
    tracing.add_argument("--from-git", metavar="FILE", help="write nothing, and say who added or changed this file")
    tracing.add_argument("--date", default="today", help="YYYY-MM-DD (default: today)")
    tracing.add_argument("--from", dest="old", help="the version before")
    tracing.add_argument("--to", dest="new", help="the version after")
    tracing.add_argument("--link", help="the commit, pull request or ticket")
    reminding = command("remind", remind, "a note stale shows from that day on", "package", "day")
    reminding.add_argument("text", nargs="?")
    hurrying = command("early", early, "let one version skip the waiting time", "package")
    hurrying.add_argument("reason", nargs="?")
    for each in (accepting, limiting, pinning, reminding, hurrying):
        each.add_argument("--drop", action="store_true", help="take it back")
    command("set", set_fields, "change fields of the facts or the decision", "package").add_argument(
        "values", nargs="+", metavar="name=value", help=f"one of: {', '.join(FACT_FIELDS | DECISION_FIELDS)}"
    )
    command("remove", remove, "forget a package in this project; others keep their facts", "package")

    section("share and set up")
    command("sync", sync, "exchange facts, never decisions").add_argument(
        "--dry-run", action="store_true", help="only say what would be copied"
    )
    command("take", take, "replace our facts with one source's", "package", "source")
    watched = command("repos", repos, "the projects and shared facts this machine knows").add_subparsers(
        metavar="action"
    )
    command("add", repos_add, "watch a project for newer facts", "folder", group=watched)
    command("remove", repos_remove, "stop watching one; its files stay", "name", group=watched)
    command("share", share, "keep a group's shared facts in the home folder", "group").add_argument(
        "--public", action="store_true", help="let other groups take them"
    )

    command("config", config_command, "show or change the project's settings").add_argument(
        "values", nargs="*", metavar="name=value"
    )
    command("install", install, "copy depbook into a project", "project").add_argument(
        "--group", help="the project's group, such as work or personal"
    )
    updating = command("update", update, "bring this project's copy of depbook up to date from GitHub")
    updating.add_argument("--ref", default="main", help="a branch, tag or commit (default: main)")
    updating.add_argument("--clone", help="read this local clone instead of GitHub")
    command("help", help_command, "this text, or one command's options").add_argument("command", nargs="*")
    parser.epilog = "\n".join(overview).lstrip() + "\n" + HELP_END
    return parser


def main(arguments: Sequence[str] | None = None) -> int:
    parser = build_parser()
    options = parser.parse_args(arguments)
    if "run" not in options:  # not OK: a check that lost its name must not pass
        parser.print_help()
        return UNSURE
    options.result = {}  # what --json prints
    if options.output == "json":
        return run_for_script(options)
    try:
        return options.run(options)
    except DepbookError as error:
        print(error, file=sys.stderr)
        return UNSURE


def run_for_script(options: argparse.Namespace) -> int:
    """One JSON object and nothing else on stdout, also when it stops early. messages is the text for people."""
    error, printed = None, io.StringIO()
    try:
        with contextlib.redirect_stdout(printed):
            code = options.run(options)
    except DepbookError as problem:
        code, error = UNSURE, str(problem)
        print(problem, file=sys.stderr)
    head = {"format": JSON_FORMAT, "depbook": VERSION, "command": options.command_name}
    result = head | {"complete": not error, "exit": code, "error": error}
    result |= options.result | {"messages": printed.getvalue().splitlines()}
    print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    return code


def run() -> int:
    """The depbook command of the PyPI package."""
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows pipes default to the ANSI code page
    return main()


if __name__ == "__main__":
    sys.exit(run())
