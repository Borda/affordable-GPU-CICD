# Agent Guide

Runs a project's GPU tests on rented machines from GitHub Actions. The repository is changing from a template into a shared workflow:

- `src/frugal_jobs/` is the new tool behind the shared workflow.
- `.modal/` and the three GPU workflows are the old template. They keep working, and test `examples/python/`, until the shared workflow replaces them.
- `examples/` holds small projects to copy from.

The [contributing guide](.github/CONTRIBUTING.md) is the master document and wins if the two disagree. This file loads into every agent session, so it states the main rules as one line each. The linked sections hold the details and are just as binding.

## Before You Start

Read the files the task touches, and open what matches the task:

- **Edit `src/` or `.modal/`** → [Coding standards](.github/CONTRIBUTING.md#coding-standards), [runner](docs/runner.md)
- **Edit a workflow** → [workflows](docs/workflows.md), [Coding standards](.github/CONTRIBUTING.md#coding-standards)
- **Fix a bug** → [Fixing bugs](.github/CONTRIBUTING.md#fixing-bugs)
- **Add or change tests** → [Writing tests](.github/CONTRIBUTING.md#writing-tests)
- **Edit `README.md` or `docs/`** → [Documentation](.github/CONTRIBUTING.md#documentation), [setup](docs/setup.md)
- **Open a pull request** → [Pull requests](.github/CONTRIBUTING.md#pull-requests), [Branch names](.github/CONTRIBUTING.md#branch-names)
- **Address review findings** → [Review findings](.github/CONTRIBUTING.md#review-findings)
- **Review a pull request or a diff** → [code review skill](.github/skills/code-review/SKILL.md); a review is read-only

Configuration outranks documentation. If `pyproject.toml`, `.pre-commit-config.yaml` or a workflow contradicts the docs, trust the config and fix or report the docs.

## Commands

```bash
uv venv && uv pip install -e . --group tests  # setup
uv run --no-sync pytest                       # CPU tests and doctests
(cd examples/python && uv venv && uv pip install -e . --group tests && uv run --no-sync pytest)  # the example
pre-commit run --all-files                    # lint and format, needs Python 3.10+
uv run --only-group docs mkdocs build --strict  # docs site
```

## Cost and Security

- **Never start a GPU run unasked.** `frugal-jobs run`, `modal run`, adding the `gpu-tests` label, dispatching `run-gpu-tests.yml` and pushing to `main` all spend Modal credits.
- **Never switch to `pull_request_target`.** It would run untrusted fork code with the Modal credentials.
- **Keep the `gpu-tests` label gate** on pull-request GPU runs, and add no free-form ref input to manual runs.
- **Never put `${{ }}` expressions inside `run:`.** Pass values through `env:`.
- **Keep job permissions minimal**, and pass only the two Modal secrets to the reusable workflow.
- **Never commit or print secrets.** `MODAL_TOKEN_ID` and `MODAL_TOKEN_SECRET` live only in repository secrets or the local environment.
- **Pin new third-party actions to a commit SHA**, with the version in a trailing comment.

## Keep in Sync

- **Log contract:** the runner writes `test-outputs/pytest-output.log` in the tested project's folder, `_modal-gpu-tests.yml` uploads it as `pytest-output`, and `label-gpu-tests.yml` downloads and shows it. Change all three together.
- **Input defaults** (GPU, Python version, test path, pytest args) are repeated in the workflows, `.modal/test_runner.py` and `docs/`.
- **Workflow or runner changes** also update the matching page in `docs/`. The README stays a short entry point: put details in `docs/`.
- **Flow changes** also update `docs/assets/how-it-works.svg`.

## Code

- **Simplest code that solves the real case**: no option, helper, branch or abstraction for later, and no code that only tests use. Ask before a change much larger than the request.
- **Any project**: the files of the old template must drop into any Python project, and `src/frugal_jobs/` must work for any language. Never make either depend on `examples/`.
- **Every rented machine ends**, also when the program that started it is killed, and clean-up touches only what belongs to the same project.
- **Fail with a clear message**: no silent fallback, and never report "passed" without a clear success.
- **A machine's output and files are untrusted**, also file names.
- **Type hints and a docstring** on every function, compatible with the `requires-python` minimum. Comments say why, and stale ones are corrected.
- **No bare `except:`**; a last-resort `except Exception` needs a comment with its reason.
- **No new runtime dependency** without agreement, and every dependency pinned to one version in `pyproject.toml`. The example package has none; test tools go in the `tests` dependency group. Each provider's package is an extra of its own, such as `frugal-jobs[modal]`.
- **Use what our packages offer** (`jsonargparse`, `rich`) before writing own code.

## Tests

- **Bug fixes start with a failing test**, and behaviour changes come with a test in `tests/`.
- **Test behaviour at run time**, never the text of a file, and assert the result a user relies on.
- **Parametrize before you add a test**, with `pytest.param(..., id="...")`.
- **Stay offline**: no test rents a machine or needs a key. Replace only the provider, the GPU and the network.
- **Mock the real class** with `create_autospec(..., spec_set=True)`, never a hand-written copy of it. A stand-in for our own interface is a subclass of it.
- **Helper functions in tests start with `_`**; tests, fixtures and functions inside another function do not.

## Workflow

- **New features need maintainer agreement first**, in an issue.
- **One logical change per pull request**; a refactor changes the source or the tests, not both.
- **Existing assertions change only** when that behaviour is what the pull request changes.
- **Review findings are claims to check**: fix a plausible one with its siblings, decline the others with a reason, and stop after the second round unless security, lost results, cost or a new fault is at stake.
- **Report security problems** as the [security policy](.github/SECURITY.md) says, never in a public issue or pull request.

## Before You Finish

- Run the tests and `pre-commit`, and report the results.
- `tests/test_modal_runner.py` covers the runner without a GPU. The image build and the GPU workflows are not covered: say so when you change them, and ask a maintainer for a GPU run.
