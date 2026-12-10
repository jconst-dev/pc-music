# Contributing

Thank you for your interest in Hardware Pulse. This guide covers how to set up a development environment and what a change needs before it can be merged.

## Setup

Follow the [installation guide](docs/installation.md). You need Python 3.12 and uv 0.13.13. Then run:

```sh
uv sync --locked --extra audio
```

The dev dependency group (pytest, ruff, and mido) is installed by default.

## Before opening a pull request

```sh
PC_MUSIC_PREFERENCES_FILE=off uv run pytest
uv run ruff check
uv run ruff format --check src tests
```

`PC_MUSIC_PREFERENCES_FILE=off` keeps the tests away from your real preferences and Studio library.

- **Keep the suite green.** Don't skip, delete, or weaken tests to make a change pass. If a test rests on a premise that is actually wrong, fix the premise and keep the test's ability to catch regressions.
- **Musical changes need evidence.** Back them with a test or a reproducible measurement (see `tools/`). Don't tune a generator just to move a metric.
- **Don't add network services or telemetry exports.** The application must keep working fully offline and loopback-only.
- **Don't commit binaries, SoundFonts, or archives** (`*.sf2`, `*.dll`, `*.zip`, and so on). Document where users can get them instead.
- **New dependencies** must have a licence compatible with the project and must be added to [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

[docs/development.md](docs/development.md) covers the code layout, the tools, and how to add a genre engine.

## Commits and pull requests

- Use short, imperative commit messages, preferably in [Conventional Commits](https://www.conventionalcommits.org/) style (`feat:`, `fix:`, `docs:`, and so on).
- Keep pull requests focused. Describe what changed, how you tested it, and any listening or platform validation you performed or still need.
- Add user-visible changes to [CHANGELOG.md](CHANGELOG.md), under *Unreleased*.

## Licence

By contributing, you agree that your contribution is licensed under the project's [MIT License](LICENSE).

## Reporting bugs

Open an issue that includes the following:
- the operating system, Python version, and FluidSynth version;
- the SoundFont you used;
- the environment variables you set;
- the steps to reproduce.

Audio problems are easier to diagnose with a short recording or the output of the **Diagnóstico** view.

Report security problems privately, as described in [SECURITY.md](SECURITY.md).
