# Contributing

Thanks for taking the time to work on PyCartograph.

## Set up a development environment

```bash
git clone https://github.com/HenokAsaye/pycartograph.git
cd pycartograph
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

This installs PyCartograph itself (editable, so changes to `src/` take effect immediately) plus `pytest`, `pytest-cov`, and `ruff`.

## Run the checks

These are the same checks CI runs on every pull request, across Python 3.11–3.13 on Linux, macOS, and Windows:

```bash
pytest                  # unit and integration tests
ruff check .             # lint
ruff format --check .    # formatting
```

To format files instead of just checking them:

```bash
ruff format .
```

To see which lines a change leaves untested:

```bash
pytest --cov=pycartograph --cov-report=term-missing
```

## Before opening a pull request

- Keep the change focused; unrelated cleanup belongs in its own PR.
- Add or update tests for any behavior change.
- Run the three checks above locally — CI runs the same ones, across every supported Python version and OS.
- Update [CHANGELOG.md](CHANGELOG.md) under `## [Unreleased]` if the change is user-visible.
- If the change affects what's installed or how the package runs (dependencies, entry points, packaged files), note that in the PR description — it may need the packaging checks in `.github/workflows/ci.yml` updated too.

## Project layout

See the "Layout" section of [README.md](README.md) for how the package is organized, and [docs/architecture.md](docs/architecture.md) for the stage contracts and dependency rules between those parts. [docs/limitations.md](docs/limitations.md) documents Python constructs the resolver and graph builder don't (yet) resolve.

## Releasing

Releasing is a maintainer task, not something a contributor needs to do. See [RELEASING.md](RELEASING.md) for the full procedure: cutting a release is pushing a `v*` git tag, and a GitHub Actions workflow builds, checks, and publishes the result.

## Reporting a security issue

Don't open a public issue for a security vulnerability — see [SECURITY.md](SECURITY.md) instead.
