# Stack: Python

Python >= 3.13 with uv: always `uv run`, never `pip install` or activate the venv.

- **Design records:** `docs/design/NNNN-*.md` from `0000-template.md`, indexed in its `README.md` (read only what it names). New feature, dependency or public interface (config keys, CLI, HTTP API, file formats): write one first.
- Never re-propose `TODO.md`'s "Decided against".

## Don't read

`uv.lock` (use `uv tree --depth 1`), `CHANGELOG.md` (use `git log`), `.venv/`, `htmlcov/`, `.coverage`, `.*_cache/`; generated wiki blocks (`<!-- generated:start/end -->`), `docs/openapi.json`.

## Commands

- Install / add: `uv sync` / `uv add <pkg>` (dev: `--dev`)
- Lint, format: `uv run ruff check --fix`, `uv run ruff format` (formats `python` blocks in `*.md` too)
- Types: `uv run mypy`
- Tests (80% floor) / integration: `uv run pytest` / `RUN_INTEGRATION=1 uv run pytest -m integration --no-cov`
- Wiki sections, `docs/openapi.json`: `uv run scripts/gen-wiki.py`
- Run: `uv run mitm-proxy --help`

## Repository map

- `src/mitm_proxy/`: the package; `config.py`, `cli.py` (Typer), `api.py` (FastAPI)
- `tests/unit/`, `tests/integration/`: pytest; integration is marked and opt-in
- `docs/wiki/`, `docs/design/`, `docs/ai/`: the wiki (`.standard.toml`, T); design records; prompts, review checklist (T)
- `contrib/`: `system-packages.txt` (apt `build:`/`runtime:`; pacman `pacman-build:`/`pacman-runtime:`); docker, k8s, systemd
- `Dockerfile`: image (T skeleton)

## Conventions

- **Types:** full annotations, `mypy --strict`. A `# type: ignore` or `noqa` states its reason.
- **Style:** ruff (line length 100). Comments say *why*. No `print`: `logging`; only the CLI writes stdout (`typer.echo`).
- **Config:** every setting through `config.SETTINGS`: `MITM_PROXY_<KEY>_FILE` > `MITM_PROXY_<KEY>` > file > default. Secrets: `secret=True`, from `_FILE`, never logged. A secret is a `Secret`: `.reveal()` where it's used; `str()` gives `********`.
- **Errors:** specific exceptions; the CLI prints one line and exits 2. No bare `except:`.
- **Dependencies:** only when the stdlib or an existing one can't; justify it, and check the name exists.
- **Tests:** each behaviour change gets a test that fails without it; no network in unit tests.
- **Never:** edit `CHANGELOG.md`, the version, `.release-please-manifest.json` or generated wiki blocks; lower the coverage floor or skip a test; add `no-docs-needed` (reviewers only), telemetry or import-time network calls.

## Definition of done

`sh scripts/checks.sh` (wiki standard, version, lock), then `uv run ruff check && uv run ruff format --check`, `uv run mypy`, `uv run pytest`, `uv run scripts/gen-wiki.py --check`, `scripts/check-manifests.sh`; with Docker, `scripts/check-markdown.sh`. And your change's docs-map pages.

## Docs map

- a setting, a command: In-Depth-Configuration, CLI-Reference (regenerate)
- a route: HTTP-API-Reference (regenerate, then document)
- `Dockerfile`, `contrib/**`: Deployment
- components; security; a failure mode; tests: Architecture-Internals (+ a record); Security; Troubleshooting; Testing-Guide

Wiki links use page names (`[Quick Start](Quick-Start)`); link new pages from `_Sidebar.md`.
