# Setup

!!! warning "This repository is being rebuilt"

    It will change from a template into a shared workflow that projects call. The [roadmap](https://github.com/Borda/affordable-GPU-CICD/issues/6) shows the plan. Until it is released, these pages describe the [last version of the template](https://github.com/Borda/affordable-GPU-CICD/tree/961bf6d75e37a5da62faaa1314b2ebcdba1400de).

## Get the files

### New project

Download the [last version of the template](https://github.com/Borda/affordable-GPU-CICD/archive/961bf6d75e37a5da62faaa1314b2ebcdba1400de.zip) into a new repository, then make it yours:

- Replace `src/sample_pkg/` and `tests/` with your code. In `pyproject.toml`, update `name`, `dynamic.version` and the mypy `files`, which all refer to the sample package.
- Update the repository links in `README.md`, `mkdocs.yml` and `pyproject.toml`.
- Adapt or delete `AGENTS.md` and `CLAUDE.md`.
- Adapt the docs site, or delete `docs/`, `mkdocs.yml`, `.github/workflows/build-docs.yml` and the `docs` dependency group together. Without `src/sample_pkg/` you can also delete `tests/test_modal_runner.py`, or keep it to test the runner.
- Follow the [license terms](#license) for the template files you keep.

### Existing project

Copy these paths from the [last version of the template](https://github.com/Borda/affordable-GPU-CICD/tree/961bf6d75e37a5da62faaa1314b2ebcdba1400de), following the [license terms](#license):

```text
.modal/
.github/workflows/_modal-gpu-tests.yml
.github/workflows/label-gpu-tests.yml
.github/workflows/run-gpu-tests.yml
```

The workflows and the container install your project with `uv pip install -e . --group tests`. Your project must therefore be an installable package, and its `pyproject.toml` needs a `tests` dependency group that includes both of these:

```toml
[dependency-groups]
tests = [
  "modal",
  "pytest",
]
```

Add `test-outputs/` to `.gitignore`. If your default branch is not `main`, change it in `run-gpu-tests.yml`.

### License

The template uses the Apache License 2.0. If you distribute its files, include a copy of its `LICENSE`, keep existing copyright notices and state in the files you changed that you changed them. Your own code can use another license.

## Add the Modal credentials

Create a token in your Modal account. In the GitHub repository, open **Settings → Secrets and variables → Actions** and add:

| Secret               | Value                   |
| -------------------- | ----------------------- |
| `MODAL_TOKEN_ID`     | Your Modal token ID     |
| `MODAL_TOKEN_SECRET` | Your Modal token secret |

## Start a run

Create a label named `gpu-tests` in the repository, then add it to an open pull request from a branch in the same repository. The workflow posts the results as a comment and removes the label. Add the label again to repeat the run.

[Pull requests from forks](workflows.md#security-model) cannot use the label.

## Cost

Modal bills by the second. Its Starter plan has no monthly fee and includes $30 of compute per month as of December 2026. See the [Modal pricing page](https://modal.com/pricing) for the current terms and GPU rates.

## Publish these docs

`build-docs.yml` builds the site on every pull request to `main`. To publish it, open **Settings → Pages** and set the source to **GitHub Actions**. The next push to `main` deploys the site.
