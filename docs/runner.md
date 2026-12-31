# Modal runner

`.modal/test_runner.py` builds a container image with your project installed, runs pytest on a GPU and copies the log back to `test-outputs/pytest-output.log`.

## Run it locally

Install the client and sign in once:

```bash
uv tool install modal
modal token new
```

Then start a run from the repository root. Each run spends Modal credits.

```bash
modal run .modal/test_runner.py

# Another GPU type
MODAL_GPU=A100 modal run .modal/test_runner.py

# Selected tests
modal run .modal/test_runner.py --test-path tests/ --pytest-args "-v -k power"
```

## Adapt it to your project

Edit `.modal/test_runner.py` to change:

- **Base image:** the argument of `modal.Image.from_registry`.
- **Dependencies:** the `uv pip install` command in `run_commands`.
- **Uploaded files:** the `ignore` list. Add any local file that must not reach the container, such as `.env`.
- **Time limit:** `timeout`, one hour by default.

## When a run fails

- **Missing credentials:** check that both secrets exist and that the pull request does not come from a fork.
- **No GPU found:** read the `GPU ENVIRONMENT CHECK` section near the start of the output.
- **Failing tests:** download the `pytest-output` artifact from the workflow run. It is kept for 30 days.
