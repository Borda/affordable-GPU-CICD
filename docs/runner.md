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

Only files tracked by git are uploaded, with their current content. Symlinks are left out. The one exception is `.modal/test_runner.py` itself, which Modal always uploads. Untracked files such as `.env` stay on your machine, so `git add` a new test before you run it.

## Adapt it to your project

Edit `.modal/test_runner.py` to change:

- **Base image:** the argument of `modal.Image.from_registry`. The image must bring its own Python. Do not use `add_python` with an image that already has PyTorch, because the tests would then run in a second Python without it.
- **Dependencies:** the `uv pip install` command in `run_commands`.
- **GPU check:** `_check_gpu` fails the run if PyTorch is missing or cannot use a GPU. Replace it if your project uses another framework.
- **Time limit:** `timeout`, one hour by default.

## When a run fails

- **Missing credentials:** check that both repository secrets exist, or run `modal token new` for local runs.
- **`GPU check failed`:** PyTorch is missing from the image or does not support its GPU or driver.
- **Missing file in the container:** check that git tracks it and that it is not a symlink.
- **Nothing runs after labelling:** the pull request comes from a fork.
- **No test output:** the image build or the Modal call failed. Read the workflow log.
