#!/usr/bin/env python3
"""Take the template's side in conflicted template-owned workflows and scripts after an update.

Template-owned: template-base (decision 0011). Stdlib only. scripts/post-update.sh runs it first,
after `copier update --conflict inline`. A file git lists as unmerged is resolved when it is in
.github/workflows/ (*.yml, *.yaml) or scripts/, is a regular file, and carries the
`Template-owned: template-<name>` marker in its first 12 lines on both sides of the conflict.
Each hunk becomes the template's lines, except that an action pin the project had already moved
to a strictly higher version keeps the project's SHA and version comment. A file with any marker
it does not understand is left as Copier wrote it, whole. It never decides pass or fail: exit 0.

Reports on standard output, and appends Markdown to $OWNED_CONFLICTS_REPORT when that is set.
Nothing resolved or left means no output at all. It calls nothing over the network.

    python3 scripts/owned-conflicts.py
"""

from __future__ import annotations

import os
import re
import secrets
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

MARKER = re.compile(r"Template-owned: template-([a-z0-9][a-z0-9-]*)")
BEFORE = "<" * 7 + " before updating"
SEPARATOR = "=" * 7
AFTER = ">" * 7 + " after updating"
HEAD_LINES = 12  # the marker must be in the first lines, as base-contract.py reads it
SHOWN = 20  # dropped lines listed per hunk
# uses: <owner>/<repo>[/<path>]@<40 hex> # v<N>[.<N>[.<N>]], optionally after "- "
PIN = re.compile(
    r"^(?P<head>\s*(?:- )?uses: )(?P<action>[\w.-]+/[\w.-]+(?:/[\w./-]+)?)"
    r"@(?P<sha>[0-9a-fA-F]{40}) # v(?P<version>\d+(?:\.\d+){0,2})\s*$"
)


class LeftAlone(Exception):
    """The file is not resolved; the message says why, for a person."""


@dataclass
class Hunk:
    line: int  # 1-based, of the opening marker
    start: int  # index of the opening marker in the file's lines
    end: int = 0  # index of the closing marker
    mine: list[str] = field(default_factory=list)  # the project's lines
    theirs: list[str] = field(default_factory=list)  # the template's lines


@dataclass
class Kept:
    action: str
    mine: str
    theirs: str


@dataclass
class Resolved:
    path: str
    hunks: list[
        tuple[Hunk, list[str], list[Kept]]
    ]  # the hunk, the project's lines dropped, pins kept


def code(text: str) -> str:
    """An inline code span that survives backticks in `text`."""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    tick = "`" * (longest + 1)
    pad = " " if longest else ""
    return f"{tick}{pad}{text}{pad}{tick}"


def fence(lines: list[str]) -> str:
    """A code fence longer than any backtick run in `lines`."""
    longest = max((len(run) for line in lines for run in re.findall(r"`+", line)), default=0)
    tick = "`" * max(3, longest + 1)
    return tick + "\n" + "\n".join(lines) + "\n" + tick


def number(version: str) -> tuple[int, int, int]:
    parts = [int(p) for p in version.split(".")]
    a, b, c = [*parts, 0, 0, 0][:3]
    return a, b, c


def marker_problem(line: str, expected: str, shape: str) -> str:
    if line.rstrip("\r") == expected:
        return f"a CR before the newline of a {shape} line"
    return f"a {shape} line with other text"


def parse(lines: list[str]) -> list[Hunk]:
    """The hunks of Copier's inline grammar, or LeftAlone for anything else."""
    hunks: list[Hunk] = []
    hunk: Hunk | None = None
    in_theirs = False
    for index, line in enumerate(lines):
        if line.startswith("<" * 7):
            if line != BEFORE:
                raise LeftAlone(marker_problem(line, BEFORE, "`<<<<<<<`"))
            if hunk is not None:
                raise LeftAlone("a second `<<<<<<<` inside a hunk")
            hunk = Hunk(line=index + 1, start=index)
            in_theirs = False
        elif line.startswith(">" * 7):
            if line != AFTER:
                raise LeftAlone(marker_problem(line, AFTER, "`>>>>>>>`"))
            if hunk is None:
                raise LeftAlone("a `>>>>>>>` outside a hunk")
            if not in_theirs:
                raise LeftAlone("a hunk without its `=======`")
            hunk.end = index
            hunks.append(hunk)
            hunk = None
        elif hunk is None:
            continue  # outside a hunk, `=======` and `|||||||` are ordinary text
        elif line.startswith("|" * 7):
            raise LeftAlone("a `|||||||` section")
        elif line.startswith(SEPARATOR):
            if line != SEPARATOR:
                raise LeftAlone(marker_problem(line, SEPARATOR, "`=======`"))
            if in_theirs:
                raise LeftAlone("a second `=======` inside a hunk")
            in_theirs = True
        else:
            (hunk.theirs if in_theirs else hunk.mine).append(line)
    if hunk is not None:
        raise LeftAlone(
            "a hunk without its `=======`" if not in_theirs else "a hunk without its end"
        )
    return hunks


def side(lines: list[str], hunks: list[Hunk], theirs: bool) -> list[str]:
    """The file as one side has it: the text outside the hunks, and that side's lines inside."""
    out: list[str] = []
    at = 0
    for hunk in hunks:
        out += lines[at : hunk.start]
        out += hunk.theirs if theirs else hunk.mine
        at = hunk.end + 1
    return out + lines[at:]


def owned(version: list[str]) -> bool:
    return MARKER.search("\n".join(version[:HEAD_LINES])) is not None


def resolve(hunk: Hunk) -> tuple[list[str], list[Kept]]:
    """The template's lines, with the project's pin where it is strictly newer."""
    pins: dict[str, list[re.Match[str]]] = {}
    for line in hunk.mine:
        if match := PIN.match(line):
            pins.setdefault(match["action"], []).append(match)
    out: list[str] = []
    kept: list[Kept] = []
    for line in hunk.theirs:
        match = PIN.match(line)
        theirs = pins.get(match["action"], []) if match else []
        if match and len(theirs) == 1 and number(theirs[0]["version"]) > number(match["version"]):
            mine = theirs[0]
            out.append(f"{match['head']}{match['action']}@{mine['sha']} # v{mine['version']}")
            kept.append(Kept(match["action"], mine["version"], match["version"]))
        else:
            out.append(line)
    return out, kept


def dropped(mine: list[str], resolved: list[str]) -> list[str]:
    """The project's lines that the resolved lines no longer hold, in order, blanks left out."""
    left = Counter(resolved)
    gone: list[str] = []
    for line in mine:
        if left[line] > 0:
            left[line] -= 1
        elif line.strip():
            gone.append(line)
    return gone


def git(root: Path, *args: str) -> bytes:
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False)
    if done.returncode != 0:
        raise LeftAlone(f"git {args[0]} failed: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout


def in_scope(path: str) -> bool:
    """The folders the contract reads markers in: workflows directly in .github/workflows/."""
    if path.startswith(".github/workflows/"):
        name = path.removeprefix(".github/workflows/")
        return "/" not in name and name.endswith((".yml", ".yaml"))
    return path.startswith("scripts/")


def process(root: Path, path: str) -> Resolved:
    """Resolve one file whole, or raise LeftAlone. A file it leaves is byte for byte as it was."""
    real = Path(os.path.realpath(root))
    target = root / path
    if target.is_symlink():
        raise LeftAlone("a symbolic link")
    if Path(os.path.realpath(target)) != real / path:
        raise LeftAlone("its path goes through a symbolic link")
    if not target.is_file():
        raise LeftAlone("not a regular file")
    original = target.read_bytes()
    try:
        text = original.decode("utf-8")
    except UnicodeDecodeError:
        raise LeftAlone("not UTF-8 text") from None
    lines = text.split("\n")
    hunks = parse(lines)
    if not hunks:
        raise LeftAlone("git lists it as unmerged but it has no conflict markers")
    for name, theirs in (("the project's", False), ("the template's", True)):
        if not owned(side(lines, hunks, theirs)):
            raise LeftAlone(
                f"no Template-owned marker in the first {HEAD_LINES} lines of {name} side"
            )

    out: list[str] = []
    notes: list[tuple[Hunk, list[str], list[Kept]]] = []
    at = 0
    for hunk in hunks:
        resolved, kept = resolve(hunk)
        notes.append((hunk, dropped(hunk.mine, resolved), kept))
        out += lines[at : hunk.start] + resolved
        at = hunk.end + 1
    out += lines[at:]
    target.write_bytes("\n".join(out).encode("utf-8"))
    try:
        git(root, "add", "--", path)
    except LeftAlone:
        target.write_bytes(original)
        raise
    return Resolved(path, notes)


def render(resolved: list[Resolved], left: list[tuple[str, str]]) -> str:
    """The report as Markdown."""
    parts: list[str] = []
    for item in resolved:
        count = len(item.hunks)
        parts.append(
            f"#### {code(item.path)}\n\nThe template's side, in {count} hunk{'s' * (count != 1)}."
        )
        for hunk, gone, kept in item.hunks:
            what = "the project's lines dropped" if gone else "no project line dropped"
            parts.append(f"Hunk at line {hunk.line}: {what}.")
            if gone:
                parts.append(
                    fence(gone[:SHOWN])
                    + (f"\nand {len(gone) - SHOWN} more" if len(gone) > SHOWN else "")
                )
            for pin in kept:
                parts.append(
                    f"- Kept the project's newer pin of {code(pin.action)}: v{pin.mine}"
                    f" (the template has v{pin.theirs})."
                )
    if left:
        parts.append(
            "#### Left for a person\n\n" + "\n".join(f"- {code(p)}: {why}" for p, why in left)
        )
    return "\n\n".join(parts) + "\n" if parts else ""


def notice(message: str) -> str:
    escaped = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return f"::notice::{escaped}"


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    listed = git(root, "diff", "--name-only", "--diff-filter=U", "-z").split(b"\0")
    resolved: list[Resolved] = []
    left: list[tuple[str, str]] = []
    for raw in sorted({os.fsdecode(p) for p in listed if p}):
        if not in_scope(raw) or ".." in raw.split("/"):
            continue
        try:
            resolved.append(process(root, raw))
        except LeftAlone as why:
            left.append((raw, str(why)))
        except OSError as why:
            left.append((raw, f"could not be read or written: {why.strerror or why}"))
    report = render(resolved, left)
    if not report:
        return
    actions = os.environ.get("GITHUB_ACTIONS") == "true"
    # The report holds the project's text: keep the log from reading it as workflow commands.
    token = secrets.token_hex(16)
    if actions:
        print(f"::stop-commands::{token}")
    print(report, end="")
    if actions:
        print(f"::{token}::")
        for item in resolved:
            print(notice(f"{item.path}: took the template's side in its conflicts"))
    path = os.environ.get("OWNED_CONFLICTS_REPORT")
    if path:
        with open(path, "a", encoding="utf-8") as out:
            out.write(report)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:  # never decide pass or fail: report and exit 0
        print(f"owned-conflicts: stopped: {error}", file=sys.stderr)
    sys.exit(0)
