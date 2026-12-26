# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
r"""Stops a commit or a push that would publish something private. scripts/hooks runs it; once per clone:

    git config core.hooksPath scripts/hooks

After a new word: python -I scripts/privacy_scan.py history    looks through every commit of every branch and tag

What is private stays outside every repository, in ~/.config/private-words.toml (or the file PRIVATE_WORDS names):

    words = ['\bmy-secret-project\b', '@my-company\.com']    # regular expressions, in any case

    [[allowed]]                         # a hit judged to be harmless
    match = "secret-project"            # the text that was found
    repository = "my-tool"              # only there, by the name on GitHub; without it everywhere
    path = "docs/history.md"            # the same for a file
    reason = "a public project of that name"
"""

import io
import os
import re
import subprocess
import sys
import tomllib
import typing
from collections.abc import Iterator
from pathlib import Path

LIST = Path(os.environ.get("PRIVATE_WORDS") or Path.home() / ".config/private-words.toml")
NOREPLY = "@users.noreply.github.com"
Line = tuple[str, str]  # where it is, and its text


def git(*arguments: str) -> str:
    command = ["git", "-c", "core.quotePath=off", *arguments]
    return subprocess.run(command, capture_output=True, check=True).stdout.decode("utf-8", errors="replace")


def added(diff: str) -> Iterator[Line]:
    """The names of the changed files, and the lines added to them."""
    path, in_header = "", False
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            path, in_header = "", True
        elif in_header and line.startswith("+++ ") and line != "+++ /dev/null":
            path = line[4:].rstrip("\t")
            yield path, path
        elif in_header and line.startswith("rename to "):
            yield line[10:], line[10:]
        elif in_header and line.startswith("Binary files "):
            print(f"Not checked, it is binary: {line}", file=sys.stderr)
            yield "a binary file", line
        elif line.startswith("@@ "):
            in_header = False
        elif not in_header and line.startswith("+"):
            yield path, line[1:]


def staged() -> Iterator[Line]:
    for who in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
        yield from address(git("var", who).split("<")[1].split(">")[0])
    yield from added(git("diff", "--cached", "--no-color", "--no-ext-diff", "--no-prefix", "--unified=0"))


def address(email: str) -> Iterator[Line]:
    if not email.endswith(NOREPLY) and email != "noreply@github.com":  # the latter: made on GitHub's pages
        sys.exit(
            f"Stopped: the commit would publish {email}. Set git config user.email to your GitHub {NOREPLY} address"
        )
    yield "the address", email


def message(path: str) -> Iterator[Line]:
    for line in Path(path).read_text(encoding="utf-8", errors="replace").split("\n"):
        if line.startswith("# ------------------------ >8"):  # git commit -v: what follows is the diff
            return
        if not line.startswith("#"):
            yield "the message", line


def pushed(remote: str) -> Iterator[Line]:
    """Every commit the remote doesn't have. Not all have passed the other hooks: a rebase skips them."""
    for update in sys.stdin.read().splitlines():
        name, ours = update.split()[2], update.split()[1]
        yield "the branch or tag", name
        if set(ours) == {"0"}:  # it is being deleted
            continue
        yield from commits(ours, "--not", f"--remotes={remote}")


def commits(*which: str) -> Iterator[Line]:
    for commit in git("rev-list", *which).split():
        for email in git("show", "--no-patch", "--format=%ae%n%ce", commit).split():
            yield from address(email)
        for line in git("show", "--no-patch", "--format=%an%n%cn%n%B", commit).split("\n"):
            yield f"the message of {commit[:8]}", line
        yield from added(
            git("show", "--format=", "--no-color", "--no-ext-diff", "--no-prefix", "--unified=0", "-m", commit)
        )


def repository() -> str:
    try:
        address = git("remote", "get-url", "origin").strip()
    except subprocess.CalledProcessError:
        address = git("rev-parse", "--show-toplevel").strip()
    return address.rstrip("/").removesuffix(".git").split("/")[-1]


def hits(lines: Iterator[Line], known: dict[str, typing.Any]) -> list[str]:
    words = [re.compile(word, re.IGNORECASE) for word in known["words"]]
    allowed = known.get("allowed", [])
    if any(not each.get("reason") for each in allowed):
        sys.exit(f"Stopped: something allowed in {LIST} has no reason")
    ours = repository()
    judged = {(each["match"].lower(), each.get("path")) for each in allowed if each.get("repository", ours) == ours}
    return [
        f"{where}: {found[0]!r} in: {text.strip()[:120]}"
        for where, text in lines
        for word in words
        for found in word.finditer(text)
        if not {(found[0].lower(), None), (found[0].lower(), where)} & judged
    ]


def main(hook: str, *arguments: str) -> None:
    try:
        known = tomllib.loads(LIST.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:  # whoever turned the hooks on wants them to check
        sys.exit(f"Stopped: no list of private words ({error}). See {Path(__file__).name} for its format")
    if not known.get("words"):
        sys.exit(f"Stopped: {LIST} has no words")
    if hook == "commit-msg":
        lines = message(arguments[0])
    elif hook == "pre-push":
        lines = pushed(arguments[0])
    else:
        lines = {"pre-commit": staged, "history": lambda: commits("--all")}[hook]()
    found = hits(lines, known)
    if found:
        sys.exit("\n  ".join(["Stopped, this looks private:", *found, f"Fix it, or judge it harmless in {LIST}"]))


if __name__ == "__main__":
    if isinstance(sys.stderr, io.TextIOWrapper):
        sys.stderr.reconfigure(encoding="utf-8")
    main(*sys.argv[1:])
