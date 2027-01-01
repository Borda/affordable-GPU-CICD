# Copilot instructions

Follow [AGENTS.md](../AGENTS.md): it states the main rules and names the sections of the [contributing guide](CONTRIBUTING.md) to read for each kind of task. This file only adds what Copilot needs when it has loaded nothing else.

For reviews, use the [code review skill](skills/code-review/SKILL.md) and stay read-only.

## Overview

The repository runs a project's GPU tests on rented machines from GitHub Actions. It is changing from a template (`.modal/` and the GPU workflows) into a shared workflow with its own tool (`src/frugal_jobs/`, Python 3.11 or newer).

## Critical constraints

- Never start a GPU run, and never remove the `gpu-tests` label gate.
- Never switch a workflow to `pull_request_target`, and never put `${{ }}` inside `run:`.
- Keys are never printed, and code from a fork never runs next to them.
- Output and files of a rented machine are untrusted.
- `src/frugal_jobs/` must work for a project in any language; only the old template expects Python.
- A bug fix starts with a failing test, and tests never rent a machine.
