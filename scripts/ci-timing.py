#!/usr/bin/env python3
"""Write this CI run's job timings to the run summary, and warn when a job nears its limit.

Template-owned: template-base (decision 0009). Stdlib only. base-ci.yml's `ci` job runs it
before the step that decides `ci`; it never decides anything itself and exits 0 on every path.
It reads the run's jobs from the GitHub API (all pages, 10 seconds per request) and writes one
row per completed job (result, time queued, run time, share of the limit, slowest step), then
the run's wall time, to $GITHUB_STEP_SUMMARY. A job whose run time reached 70% of the limit
(CI_TIMEOUT_MINUTES, 15 when unset) gets a ::warning:: annotation. If the API can't be read it
prints one ::notice:: and stops.

Inputs (environment): GH_TOKEN, GITHUB_API_URL, GITHUB_REPOSITORY, GITHUB_RUN_ID,
GITHUB_RUN_ATTEMPT, GITHUB_STEP_SUMMARY, CI_TIMEOUT_MINUTES.

    python3 scripts/ci-timing.py
"""

from __future__ import annotations

import json
import math
import os
import sys
import urllib.request
from datetime import datetime
from typing import Any

DEFAULT_LIMIT = 15  # minutes, as base-ci.yml's timeout-minutes when CI_TIMEOUT_MINUTES is unset
WARN_AT = 0.7
PER_PAGE = 100
MAX_PAGES = 50
TIMEOUT = 10  # seconds per request


def when(value: object) -> datetime | None:
    """An API timestamp (`2026-12-01T01:58:10Z`), or None if missing or unreadable."""
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def seconds(start: object, end: object) -> float | None:
    a, b = when(start), when(end)
    return (b - a).total_seconds() if a and b and b >= a else None


def duration(secs: float | None) -> str:
    if secs is None:
        return "-"
    secs = round(secs)
    return f"{secs // 60}m {secs % 60:02d}s" if secs >= 60 else f"{secs}s"


def cell(text: object) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def limit_minutes() -> float:
    raw = os.environ.get("CI_TIMEOUT_MINUTES", "").strip()
    try:
        value = float(raw) if raw else DEFAULT_LIMIT
    except ValueError:
        value = 0
    if not math.isfinite(value) or value <= 0:
        print(f"::notice::CI_TIMEOUT_MINUTES isn't a number of minutes: using {DEFAULT_LIMIT}")
        return DEFAULT_LIMIT
    return value


def fetch_jobs() -> list[dict[str, Any]]:
    """Every job of this run attempt, all pages. Raises on anything unreadable."""
    api = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
    if not api.startswith(("https://", "http://")):
        raise ValueError(f"GITHUB_API_URL isn't an http(s) URL: {api}")
    repo, run = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_RUN_ID"]
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT") or "1"
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token := os.environ.get("GH_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    jobs: list[dict[str, Any]] = []
    for page in range(1, MAX_PAGES + 1):
        url = f"{api}/repos/{repo}/actions/runs/{run}/attempts/{attempt}/jobs"
        query = f"{url}?per_page={PER_PAGE}&page={page}"
        request = urllib.request.Request(query, headers=headers)  # noqa: S310 - http(s), checked above
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310
            data = json.load(response)
        batch = data["jobs"]
        if not isinstance(batch, list):
            raise TypeError("jobs is not a list")
        jobs += batch
        total = data.get("total_count")
        if not batch or (len(jobs) >= int(total) if total is not None else len(batch) < PER_PAGE):
            break
    return jobs


def slowest_step(job: dict[str, Any]) -> str:
    timed = [
        (secs, step.get("name") or "?")
        for step in job.get("steps") or []
        if isinstance(step, dict)
        and (secs := seconds(step.get("started_at"), step.get("completed_at"))) is not None
    ]
    if not timed:
        return "-"
    secs, name = max(timed, key=lambda t: t[0])
    return f"{cell(name)} ({duration(secs)})"


def report(jobs: list[dict[str, Any]], limit: float) -> tuple[list[str], list[str]]:
    """The summary's Markdown lines and the warning annotations."""
    done = [j for j in jobs if isinstance(j, dict) and j.get("status") == "completed"]
    lines = [
        f"### Job timings (limit {limit:g} minutes)",
        "",
        "| Job | Result | Queued | Ran | Of limit | Slowest step |",
        "|---|---|---|---|---|---|",
    ]
    warnings = []
    for job in done:
        name = job.get("name") or "?"
        ran = seconds(job.get("started_at"), job.get("completed_at"))
        queued = seconds(job.get("created_at"), job.get("started_at"))
        share = f"{ran / (limit * 60):.0%}" if ran is not None else "-"
        lines.append(
            f"| {cell(name)} | {cell(job.get('conclusion') or '?')} | {duration(queued)}"
            f" | {duration(ran)} | {share} | {slowest_step(job)} |"
        )
        if ran is not None and ran >= WARN_AT * limit * 60:
            warnings.append(
                f"::warning::{name} ran {duration(ran)}, {share} of its {limit:g}-minute limit:"
                " speed it up or raise the repository variable CI_TIMEOUT_MINUTES"
            )
    if not done:
        lines.append("| (no completed job) | | | | | |")
    starts = [t for j in jobs if isinstance(j, dict) if (t := when(j.get("created_at")))]
    ends = [t for j in done if (t := when(j.get("completed_at")))]
    wall = (max(ends) - min(starts)).total_seconds() if starts and ends else None
    lines += ["", f"Wall time, first job queued to last job finished: {duration(wall)}", ""]
    return lines, warnings


def main() -> int:
    limit = limit_minutes()
    try:
        jobs = fetch_jobs()
    except Exception as e:  # the summary is optional: never fail the run
        print(f"::notice::no timing summary: couldn't read this run's jobs from the API ({e})")
        return 0
    lines, warnings = report(jobs, limit)
    text = "\n".join(lines) + "\n"
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    try:
        if not summary:
            raise OSError("GITHUB_STEP_SUMMARY is not set")
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text)
    except OSError as e:
        print(f"::notice::couldn't write the run summary ({e}); the timings:")
        print(text)
    for warning in warnings:
        print(warning)
    return 0


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # exit 0 on every path (decision 0009)
        print(f"::notice::no timing summary: {e}")
    sys.exit(0)
