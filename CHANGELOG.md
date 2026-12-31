# Changelog

All notable changes to this project are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/), and version
numbers follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.0] - 2026-12-31

### Added

- Repository scanner, `ast`-based parser, cross-file resolver, and typed graph builder
  (`CONTAINS`, `CALLS`, `IMPORTS`, `INHERITS` edges) for Python repositories.
- Change-impact analysis: given changed symbols between two revisions (or a pull request),
  classifies everything reachable as `direct`, `transitive`, or `uncertain`.
- `pycartograph graph`, `pycartograph impact`, `pycartograph view`, `pycartograph pulls`,
  `pycartograph history`, and `pycartograph config` CLI commands, plus an interactive session
  when run with no arguments.
- `Project` facade as the public library entry point, exported from the top-level
  `pycartograph` package along with its result types and exceptions.
- Local web viewer for exploring a graph JSON file and walking an impact report hop by hop.
- `pycartograph --version` (`-V`) prints the installed version.
- `py.typed` marker, so type checkers trust the package's annotations.
- Cross-platform support for Linux, macOS, and Windows, including token-based GitHub
  authentication that works the same way on every platform.

[Unreleased]: https://github.com/HenokAsaye/pycartograph/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/HenokAsaye/pycartograph/releases/tag/v0.1.0
