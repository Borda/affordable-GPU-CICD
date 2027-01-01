# Workflows

| Workflow               | Trigger                                               | Purpose                                               |
| ---------------------- | ----------------------------------------------------- | ----------------------------------------------------- |
| `label-gpu-tests.yml`  | `gpu-tests` label on a pull request                   | Test the pull request and comment with the results    |
| `run-gpu-tests.yml`    | Push to `main` or manual run                          | Test after a merge, or test a branch or tag on demand |
| `_modal-gpu-tests.yml` | Called by the two above                               | Run the tests on Modal and upload the log             |
| `ci_testing.yml`       | Push to `main` and pull requests to `main`            | Run the regular CPU tests                             |
| `build-docs.yml`       | Push to `main`, pull requests to `main` or manual run | Build this site, and publish it from `main`           |

## Inputs

Set these under `with:` in `label-gpu-tests.yml` or `run-gpu-tests.yml`:

| Input            | Default  | Meaning                                                                |
| ---------------- | -------- | ---------------------------------------------------------------------- |
| `project_dir`    | `.`      | Folder of the project to test; not in the last version of the template |
| `gpu`            | `L4`     | Modal GPU type                                                         |
| `python_version` | `3.12`   | Python on the GitHub runner, not in the Modal container                |
| `test_path`      | `tests/` | Path passed to pytest                                                  |
| `pytest_args`    | `-v`     | Extra pytest arguments                                                 |

```yaml
uses: ./.github/workflows/_modal-gpu-tests.yml
with:
  gpu: "A100"
  test_path: "tests/gpu/"
  pytest_args: "-v -x"
```

A manual run asks for the branch or tag and the GPU type.

## Results

A run passes only if PyTorch can compute on the GPU and pytest exits with code 0. A run that selects no tests fails, because pytest then exits with code 5.

The log is uploaded as the `pytest-output` artifact and kept for 30 days. If the run stops before Modal starts, for example because the installation fails, there is no log and the comment says so. Label runs also post it as a comment, cut to its last 60,000 bytes. The comment names the tested commit, because newer commits may have been pushed in the meantime.

## Security model

GPU runs cost money and need your Modal credentials, so they never start by themselves on a pull request. Someone with at least triage access to the repository has to add the `gpu-tests` label first.

The label workflow skips pull requests from forks: nothing runs, no comment is posted and the label stays. It also uses the `pull_request` event, for which GitHub by default passes no repository secrets to forks. To test a fork's change, review it and push it to a branch in your own repository.

The skip only avoids runs that would fail. It is not a protection, because a fork can edit the workflow in its pull request. In a private repository, keep **Send secrets to workflows from pull requests** turned off under **Settings → Actions → General**.

A manual run accepts only branches and tags of your repository, so it cannot start a fork's code either. Anyone with write access can still change the workflows and use the credentials.

!!! warning "Do not switch to `pull_request_target`"

    That event makes your secrets available to workflows for fork pull requests, so untrusted code could run with your Modal credentials.
