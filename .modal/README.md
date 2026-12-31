# Modal GPU test runner

`test_runner.py` builds a container image with your project installed, runs pytest on a Modal GPU and saves the log to `test-outputs/pytest-output.log`.

Run it from the repository root. Each run spends Modal credits.

```bash
uv tool install modal
modal token new
modal run .modal/test_runner.py
```

Apart from this runner, only files tracked by git are uploaded, so `git add` new files first.

See the [runner guide](https://github.com/Borda/affordable-GPU-CICD/blob/main/docs/runner.md) for options, adapting the image and troubleshooting.
