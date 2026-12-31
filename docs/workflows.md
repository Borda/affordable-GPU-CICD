# Workflows

| Workflow               | Trigger                             | Purpose                                            |
| ---------------------- | ----------------------------------- | -------------------------------------------------- |
| `label-gpu-tests.yml`  | `gpu-tests` label on a pull request | Test the pull request and comment with the results |
| `run-gpu-tests.yml`    | Push to `main` or manual dispatch   | Test after a merge, or test any ref on demand      |
| `_modal-gpu-tests.yml` | Called by the two above             | Run the tests on Modal and upload the log          |
| `ci_testing.yml`       | Push to `main` and pull requests    | Run the regular CPU tests                          |

## Inputs

Set these under `with:` in `label-gpu-tests.yml` or `run-gpu-tests.yml`:

| Input            | Default  | Meaning                                                 |
| ---------------- | -------- | ------------------------------------------------------- |
| `gpu`            | `L4`     | Modal GPU type                                          |
| `python_version` | `3.10`   | Python on the GitHub runner, not in the Modal container |
| `test_path`      | `tests/` | Path passed to pytest                                   |
| `pytest_args`    | `-v`     | Extra pytest arguments                                  |

```yaml
uses: ./.github/workflows/_modal-gpu-tests.yml
with:
  gpu: "A100"
  test_path: "tests/gpu/"
  pytest_args: "-v -k gpu"
```

A manual dispatch asks for the ref and the GPU type.

## Security model

GPU runs cost money and need your Modal credentials, so they never start by themselves on a pull request. Someone with permission to label it has to add `gpu-tests` first.

The label workflow uses the `pull_request` event, for which GitHub does not pass repository secrets to pull requests from forks. A labelled fork pull request therefore cannot reach Modal, and its GPU run fails. To test such a change, review it and push it to a branch in your own repository.

!!! warning "Do not switch to `pull_request_target`"

    That event makes your secrets available to workflows for fork pull requests, so untrusted code could run with your Modal credentials.
