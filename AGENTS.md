# AGENTS.md

mitm-proxy: Async Python MITM proxy with a self-signed CA — HTTP/1.1 & HTTP/2, pluggable middleware for inspecting and rewriting traffic in flight.
The one instruction file for AI assistants (the tool files point here). Read `.agents/stack.md` with it.

## How to work

1. Changing a convention is the user's call: propose it, don't apply it.
2. A decision (layout, conventions, sources, dependencies, a public interface) gets a design record where `.agents/stack.md` says: **stop for approval**.
3. A human reviews every change. Report what you skipped or couldn't check; never claim an unrun check passed.
4. Choose what can be undone and say so. Ask, with your recommendation and why, when the answer is the user's and changes what follows, or can't be undone.
5. Reply tersely: the result, then what you need from the user. No preamble, recaps or restated plans.
6. Ending a session? List what you left (worktrees, local and remote branches, temp files, processes, containers), whether each is safe to remove and why, and remove only what the user approves.
7. Review your own change once: fix what a user would hit, always security and data loss; list the rest in the PR as known limits. Again only if a fix touched security, data or pass/fail; a third round needs the user's yes. Findings now edge cases? Stop and say so. Others' reviews aren't limited.

## Briefing another agent

The brief stands alone: it has none of this session. Name each principle, standard or decision in full, with its meaning. Separate decided from open; give exact paths, the deliverable, where to stop.

## Don't read

`.graphify/`, `graphify-out/`, paths `.agents/stack.md` lists, and what the project marks as evidence, generated or archived. List a new large or generated path there; deny `Read` on it in `.claude/settings.json`.

## Repository map

T = template-owned: never edit; fixes come by update PR. Report a bug in one by issue to its template (`_src_path` in its `.copier-answers.*.yml`).

- `.agents/stack.md`: the stack's map, conventions, checks (T)
- `.github/workflows/`, `scripts/`: CI and its scripts (T), except what `.agents/stack.md` marks as the project's
- `.gitleaks.toml`: the project's secret-scan allow-list, each entry with why; extends `.gitleaks.base.toml` (T)

## Never

- Push to `main`, create tags or releases, or edit `.copier-answers.*.yml`. Every other `gh` command is allowed.
- Change another codebase from here (repos, submodules, dependencies), even when asked: use its issues, never a PR, or the user opens a session there. Search them (`gh issue list -R <owner/repo> --state all -S <terms>`); comment on a match. Else fill its issue form (or the owner's `.github` repo's), every field: the user owns the repo? File it, give the link. If not, draft it for their yes. No form? Hand-write only on their yes, saying why. Say an agent filed it, as a request, not approval; in a public repo, nothing private. A workaround stays minimal, links the issue and goes when the fix lands.
- Credit an AI in commits or PRs: no co-author trailers, bylines or session links.
- Commit secrets or what `.gitignore` keeps out (evidence, keys, private folders).
- Weaken a check (loosen `scripts/checks.sh`, a `scripts/checks.d/` check or the secret scan, add `continue-on-error`) or bypass a permission denial, hook or rule; if one seems wrong, say so.
- Grow this file, `.agents/stack.md` or the tool files past the context budget (`sh scripts/checks.sh`, CI-checked): be terse.

## Definition of done

`sh scripts/checks.sh` and, with Docker, `scripts/check-docs-secrets.sh`: all pass.
