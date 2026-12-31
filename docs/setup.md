# Setup

## 1. Get the files

For a new project, [create a repository from the template](https://github.com/Borda/affordable-GPU-CICD/generate). For an existing project, copy these paths:

```text
.modal/
.github/workflows/_modal-gpu-tests.yml
.github/workflows/label-gpu-tests.yml
.github/workflows/run-gpu-tests.yml
```

The workflows install your package with `uv pip install -e . --group tests`. Your `pyproject.toml` therefore needs a `tests` dependency group that includes `modal`:

```toml
[dependency-groups]
tests = [
  "pytest",
  "modal",
]
```

## 2. Add the Modal credentials

Create a token in your Modal account. In the GitHub repository, open **Settings → Secrets and variables → Actions** and add:

| Secret               | Value                   |
| -------------------- | ----------------------- |
| `MODAL_TOKEN_ID`     | Your Modal token ID     |
| `MODAL_TOKEN_SECRET` | Your Modal token secret |

## 3. Start a run

Create a label named `gpu-tests` in the repository, then add it to an open pull request. The workflow posts the results as a comment and removes the label. Add the label again to repeat the run.

GPU runs spend Modal credits. See the [Modal pricing page](https://modal.com/pricing) for current rates.
