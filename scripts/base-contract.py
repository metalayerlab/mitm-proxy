#!/usr/bin/env python3
"""Check the stack contract between template-base and the overlays stacked on it.

Template-owned: template-base (decision 0001). Stdlib only. Base names no overlay: it
learns them from the answers files (`.copier-answers.<name>.yml`, and
`.copier-answers.stack-<name>.yml` for the one stack overlay) and from the
`Template-owned: template-<name>` marker at the top of every template-owned script and
workflow. It fails when:

  - there isn't exactly one stack overlay's answers file, or base's is missing;
  - a slot is missing (base expects it by a fixed name; the stack overlay fills it);
  - a template-owned file names a template with no answers file, or a workflow or
    drop-in doesn't carry its owner's prefix;
  - a template-owned drop-in takes a project's name: `90`-`99` or `NN-project-*`
    (decision 0008; an unmarked drop-in is the project's, whatever its name);
  - a composite file the stack overlay owns lacks an entry base depends on;
  - the project's .gitleaks.toml doesn't extend base's .gitleaks.base.toml (decision 0006);
  - the files every AI assistant session loads are over their context budget;
  - a template-owned workflow job's `runs-on` reads CI_RUNNER other than through GUARD,
    or a template-owned workflow's jobs can't be read (decision 0009).

It warns on standard error, never failing, for the same in a project's own workflow, for
a `runs-on` naming `self-hosted` in any workflow, and for a job with `runs-on` and no
`timeout-minutes` in any workflow, or any workflow whose jobs it can't read for that (decision
0009; a template-owned job without one becomes an error once every overlay carries limits).

    python3 scripts/base-contract.py   (scripts/checks.d/00-base.sh runs it)
"""

from __future__ import annotations

import json
import os
import re
import sys
import tomllib
from pathlib import Path

# Fixed names base expects and the stack overlay fills.
SLOTS = {
    ".github/workflows/stack-ci.yml": "on:\n  workflow_call",
    ".github/dependabot.yml": "package-ecosystem: github-actions",
    ".agents/stack.md": "",
    ".gitignore": "",
    ".pre-commit-config.yaml": "",
    ".claude/settings.json": "",
    "README.md": "",
    ".github/pull_request_template.md": "Template problem found?",
    ".github/ISSUE_TEMPLATE/config.yml": "/security/advisories/new",
}

# Entries base's rules depend on, in the composite files a tool can't split.
GITIGNORE = [".env", ".env.*", "secrets/", "*.pem", "*.key", "private/",
             ".claude/settings.local.json", "CLAUDE.local.md",
             ".graphify/", "graphify-out/"]  # fmt: skip
PRE_COMMIT = ["id: gitleaks"]
ALLOW = ["Bash(gh:*)"]
DENY = [
    "Edit(.copier-answers.*.yml)",
    "Bash(git push * main)", "Bash(git push * main *)",
    "Bash(git push *:main)", "Bash(git push *:main *)",
    "Bash(git push *refs/heads/main)", "Bash(git push *refs/heads/main *)",
    "Bash(git push *--force*)", "Bash(git push * -f*)",
    "Bash(git push *+*)", "Bash(git push *--mirror*)",
    "Bash(git push *--tags*)", "Bash(git push *--follow-tags*)", "Bash(git tag:*)",
    "Bash(gh release:*)", "Bash(gh api *releases*)",
    "Bash(gh repo delete:*)", "Bash(gh repo archive:*)",
    "Bash(gh pr create *-R *)", "Bash(gh pr create *--repo*)",
    "Read(./.graphify/**)", "Read(./graphify-out/**)",
    "Read(.env)", "Read(.env.*)", "Read(secrets/**)",
]  # fmt: skip
HOOK = "scripts/repo-boundary.py"
# The project's gitleaks allow-list extends base's, for the default rules and base's entries (0006).
GITLEAKS, GITLEAKS_BASE = ".gitleaks.toml", ".gitleaks.base.toml"

# Characters (~4 per token). AGENTS.md and .agents/stack.md are loaded together, so they
# share AGENTS.md's budget. Raising one is a change to template-base, never local.
BUDGET = {
    ("AGENTS.md", ".agents/stack.md"): 9000,
    ("CLAUDE.md",): 600,
    ("GEMINI.md",): 300,
    (".cursor/rules/project.mdc",): 300,
    (".github/copilot-instructions.md",): 700,
}

MARKER = re.compile(r"Template-owned: template-([a-z0-9][a-z0-9-]*)")
ANSWERS = re.compile(r"^\.copier-answers\.(stack-)?([a-z0-9][a-z0-9-]*)\.yml$")
DROP_INS = ["scripts/checks.d", "scripts/post-update.d", "scripts/bootstrap.d"]
# A project's own drop-ins (decision 0008): templates number theirs 00-89 and never say `project`.
PROJECT_DROP_IN = re.compile(r"^(9\d-|\d+-project[-.])")
# A self-hosted runner only for a private repository (decision 0009): the one way to read CI_RUNNER.
GUARD = "${{ github.event.repository.private && vars.CI_RUNNER || 'ubuntu-latest' }}"
# The limit of a job that runs on pull requests (decision 0009): 15 minutes unless raised.
LIMIT = "${{ fromJSON(vars.CI_TIMEOUT_MINUTES || '15') }}"
JOB = re.compile(r"^  ([A-Za-z_][\w-]*|\"[^\"]+\"|'[^']+'):\s*(#.*)?$")


def owners(root: Path, errors: list[str]) -> dict[str, bool]:
    """Template name -> is it the stack overlay, from the answers files."""
    found: dict[str, bool] = {}
    for path in sorted(root.glob(".copier-answers.*.yml")):
        if match := ANSWERS.match(path.name):
            found[match.group(2)] = bool(match.group(1))
    stacks = sorted(name for name, stack in found.items() if stack)
    if "base" not in found or found["base"]:
        errors.append("error: .copier-answers.base.yml is missing: apply template-base first")
    if len(stacks) != 1:
        have = ", ".join(f".copier-answers.stack-{s}.yml" for s in stacks) or "none"
        errors.append(
            "error: exactly one stack overlay's answers file (.copier-answers.stack-*.yml)"
            f" is needed; found: {have}"
        )
    return found


def owned_files(root: Path) -> list[Path]:
    paths = [p for p in (root / ".github/workflows").glob("*") if p.is_file()]
    paths += [
        p for p in (root / "scripts").rglob("*") if p.is_file() and "__pycache__" not in p.parts
    ]
    return sorted(paths)


def check_owners(root: Path, found: dict[str, bool], errors: list[str]) -> None:
    for path in owned_files(root):
        rel = path.relative_to(root).as_posix()
        try:
            head = "\n".join(path.read_text(encoding="utf-8").splitlines()[:12])
        except UnicodeDecodeError:  # one type per clause: ruff formats a bare tuple by target
            continue
        except OSError:
            continue
        match = MARKER.search(head)
        if not match:
            continue  # the project's own file
        owner = match.group(1)
        if owner not in found:
            errors.append(
                f"error: {rel}: owned by template-{owner},"
                f" which has no answers file (.copier-answers.*{owner}.yml)"
            )
            continue
        drop_in = any(rel.startswith(d + "/") for d in DROP_INS)
        if drop_in and PROJECT_DROP_IN.match(path.name):
            errors.append(
                f"error: {rel}: template-{owner}'s drop-in takes a project's name"
                " (90-99 or NN-project-*, decision 0008): number it 00-89"
            )
            continue
        if owner == "base" or rel in SLOTS:
            continue
        name = path.name
        if drop_in:
            name = re.sub(r"^\d+-", "", name)
            prefixed = name.startswith(owner + "-") or name == owner + ".sh"
        elif rel.startswith(".github/workflows/"):
            prefixed = name.startswith(owner + "-")
        else:
            prefixed = True  # a script: the marker is enough
        if not prefixed:
            errors.append(
                f"error: {rel}: template-{owner}'s file must be named {owner}-* (ownership by name)"
            )


def check_slots(root: Path, errors: list[str]) -> None:
    for slot, needs in SLOTS.items():
        path = root / slot
        if not path.is_file():
            errors.append(f"error: {slot} is missing: it's a slot the stack overlay fills")
        elif needs and needs not in path.read_text(encoding="utf-8"):
            errors.append(f"error: {slot} lacks {needs!r}")


def check_composites(root: Path, errors: list[str]) -> None:
    if (path := root / ".gitignore").is_file():
        lines = {line.strip() for line in path.read_text(encoding="utf-8").splitlines()}
        if missing := [e for e in GITIGNORE if e not in lines]:
            errors.append(f"error: .gitignore lacks base's entries: {', '.join(missing)}")
    if (path := root / ".pre-commit-config.yaml").is_file():
        text = path.read_text(encoding="utf-8")
        if missing := [e for e in PRE_COMMIT if e not in text]:
            errors.append(f"error: .pre-commit-config.yaml lacks the {', '.join(missing)} hook")
    if (path := root / ".claude/settings.json").is_file():
        try:
            settings = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            errors.append(f"error: .claude/settings.json is not valid JSON: {e}")
            return
        permissions = settings.get("permissions", {})
        if missing := [e for e in ALLOW if e not in permissions.get("allow", [])]:
            errors.append(f"error: .claude/settings.json allow lacks: {', '.join(missing)}")
        if missing := [e for e in DENY if e not in permissions.get("deny", [])]:
            errors.append(f"error: .claude/settings.json deny lacks: {', '.join(missing)}")
        if HOOK not in json.dumps(settings.get("hooks", {})):
            errors.append(f"error: .claude/settings.json lacks the {HOOK} PreToolUse hook")


def check_gitleaks(root: Path, errors: list[str]) -> None:
    try:
        extend = tomllib.loads((root / GITLEAKS).read_text(encoding="utf-8")).get("extend", {})
    except (OSError, tomllib.TOMLDecodeError) as e:
        errors.append(f"error: {GITLEAKS}: {e}")
        return
    if extend.get("path") != GITLEAKS_BASE:
        errors.append(
            f"error: {GITLEAKS} must extend base's rules and allow-list: sh scripts/post-update.sh"
            f" migrates a file from before template-base decision 0006; otherwise, under [extend],"
            f' set path = "{GITLEAKS_BASE}" in place of useDefault = true'
        )


def check_budget(root: Path, errors: list[str]) -> None:
    for names, limit in BUDGET.items():
        size = sum(len(p.read_text(encoding="utf-8")) for n in names if (p := root / n).is_file())
        if size > limit:
            errors.append(
                f"error: {' + '.join(names)}: {size} characters,"
                f" over the context budget of {limit}: keep rules terse"
            )


def workflow_jobs(text: str) -> dict[str, list[str]] | None:
    """Each job's lines under the top-level `jobs:` (keys at two spaces), or None if unreadable."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if re.match(r"jobs:\s*(#.*)?$", line)), None)
    if start is None:  # `jobs: {}` is readable: no jobs
        return {} if re.search(r"^jobs:\s*\{\s*\}\s*(#.*)?$", text, re.M) else None
    jobs: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in lines[start + 1 :]:
        body = line.lstrip(" ")
        if not body or body.startswith("#"):
            continue
        indent = len(line) - len(body)
        if body.startswith("\t") and indent < 4:
            return None  # tab indentation
        if indent == 0:
            break  # the next top-level key
        if indent == 2:
            if not (match := JOB.match(line)):
                return None  # flow style, a list, or another indentation
            current = jobs.setdefault(match.group(1).strip("\"'"), [])
        elif current is None or indent < 4:
            return None
        else:
            current.append(line)
    return jobs


def runs_on(lines: list[str]) -> str:
    """A job's `runs-on:` value with any lines nested under it, comments dropped."""
    for i, line in enumerate(lines):
        if match := re.match(r"    runs-on:(.*)$", line):
            value = [match.group(1)]
            for more in lines[i + 1 :]:
                if len(more) - len(more.lstrip(" ")) <= 4:
                    break
                value.append(more)
            return "\n".join(re.sub(r"(^|\s)#.*$", "", v).strip() for v in value).strip()
    return ""


# Each workflow's path, whether it is template-owned, and its jobs (None if unreadable).
Workflows = list[tuple[str, bool, dict[str, list[str]] | None]]


def read_workflows(root: Path, warnings: list[str]) -> Workflows:
    """Each workflow's path, whether it is template-owned, and its jobs (None if unreadable)."""
    found: Workflows = []
    workflows = (root / ".github/workflows").glob("*")
    for path in sorted(p for p in workflows if p.suffix in (".yml", ".yaml") and p.is_file()):
        rel = path.relative_to(root).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as e:  # its marker can't be read either: the project's
            warnings.append(f"warning: {rel}: can't read it to check its runners and limits: {e}")
            continue
        except OSError as e:
            warnings.append(f"warning: {rel}: can't read it to check its runners and limits: {e}")
            continue
        owned = bool(MARKER.search("\n".join(text.splitlines()[:12])))
        found.append((rel, owned, workflow_jobs(text)))
    return found


def check_runners(workflows: Workflows, errors: list[str], warnings: list[str]) -> None:
    """Only GUARD reads CI_RUNNER (decision 0009): an error if template-owned, else a warning."""
    for rel, owned, jobs in workflows:
        report, level = (errors.append, "error") if owned else (warnings.append, "warning")
        if jobs is None:
            report(
                f"{level}: {rel}: can't read its jobs to check their runners: write `jobs:`"
                " in block style, job keys at two spaces and their keys at four, with no tabs"
            )
            continue
        for job, lines in jobs.items():
            if any(line.startswith("    uses:") for line in lines):
                continue  # a calling job: the called workflow's jobs pick their runner
            value = runs_on(lines)
            if "CI_RUNNER" in value and value.strip("\"'") != GUARD:
                report(
                    f"{level}: {rel}: job {job} reads CI_RUNNER without the guard, so a public"
                    f" repository could run on a self-hosted runner: write runs-on: {GUARD}"
                    " (template-base decision 0009)"
                )
            if "self-hosted" in value:
                warnings.append(
                    f"warning: {rel}: job {job} names self-hosted in runs-on, which no guard keeps"
                    f" off a public repository: prefer runs-on: {GUARD} with CI_RUNNER set"
                )


def check_limits(workflows: Workflows, warnings: list[str]) -> None:
    """Every job with `runs-on` has a `timeout-minutes` (decision 0009): a warning for now, whoever
    owns the file. A calling job can't carry one; the called workflow's jobs do."""
    for rel, _owned, jobs in workflows:
        if jobs is None:
            warnings.append(
                f"warning: {rel}: can't read its jobs to check their time limits: write `jobs:`"
                " in block style, job keys at two spaces and their keys at four, with no tabs"
            )
            continue
        for job, lines in jobs.items():
            if any(line.startswith("    uses:") for line in lines):
                continue
            keys = {m[1] for line in lines if (m := re.match(r"    ([\w-]+):", line))}
            if "runs-on" in keys and "timeout-minutes" not in keys:
                warnings.append(
                    f"warning: {rel}: job {job} has no timeout-minutes, so a hung run holds its"
                    f" runner for 360 minutes: add timeout-minutes: {LIMIT} (template-base decision"
                    " 0009; a template-owned job without one will fail)"
                )


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    errors: list[str] = []
    warnings: list[str] = []
    found = owners(root, errors)
    check_slots(root, errors)
    check_owners(root, found, errors)
    check_composites(root, errors)
    check_gitleaks(root, errors)
    check_budget(root, errors)
    workflows = read_workflows(root, warnings)
    check_runners(workflows, errors, warnings)
    check_limits(workflows, warnings)
    for warning in warnings:  # standard error: checks.sh's standard output stays `00-base OK`
        print(warning, file=sys.stderr)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::warning::{warning.removeprefix('warning: ')}", file=sys.stderr)
    if errors:
        print("\n".join(errors))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
