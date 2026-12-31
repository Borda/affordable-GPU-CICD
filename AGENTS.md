# Agent Guide

Template repository for running a project's GPU tests on [Modal](https://modal.com) from GitHub Actions. The product is `.modal/` and the three GPU workflows; `src/sample_pkg/` and `tests/` are placeholders that users replace.

## Before You Start

- Read the files the task touches, then [README.md](README.md) for the flow and [.modal/README.md](.modal/README.md) for the runner.
- Configuration outranks documentation. If `pyproject.toml`, `.pre-commit-config.yaml` or a workflow contradicts a README, trust the config and fix or report the README.

## Commands

```bash
uv venv && uv pip install -e . --group tests  # setup
uv run --no-sync pytest                       # CPU tests and doctests
pre-commit run --all-files                    # lint and format
uv run --only-group docs mkdocs build --strict  # docs site
```

## Cost and Security

- **Never start a GPU run unasked.** `modal run`, adding the `gpu-tests` label, dispatching `run-gpu-tests.yml` and pushing to `main` all spend Modal credits.
- **Never switch to `pull_request_target`.** It would run untrusted fork code with the Modal credentials.
- **Keep the `gpu-tests` label gate** on pull-request GPU runs.
- **Never commit or print secrets.** `MODAL_TOKEN_ID` and `MODAL_TOKEN_SECRET` live only in repository secrets or the local environment.
- **Pin new third-party actions to a commit SHA**, with the version in a trailing comment.

## Keep in Sync

- **Log contract:** the runner writes `test-outputs/pytest-output.log`, `_modal-gpu-tests.yml` uploads it as `pytest-output`, and `label-gpu-tests.yml` downloads and parses it. Change all three together.
- **Input defaults** (GPU, Python version, test path, pytest args) are repeated in the workflows, `.modal/test_runner.py`, both READMEs and `docs/`.
- **Workflow or file changes** also update the diagram, file tree and workflow table in `README.md`, and the matching page in `docs/`.

## Code

- Keep it minimal: the GPU files must drop into any Python project, so never make them depend on `sample_pkg`.
- Keep the placeholder package free of runtime dependencies; test tools go in the `tests` dependency group.
- Type-hint every function, and stay compatible with the `requires-python` minimum.
- Cover behaviour changes with a test in `tests/`; a bug fix starts with a failing test.

## Before You Finish

- Run the tests and `pre-commit`, and report the results.
- Changes to `.modal/` or the GPU workflows are not covered by CPU tests. Say so, and ask a maintainer for a GPU run.
