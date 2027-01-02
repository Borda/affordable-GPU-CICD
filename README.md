# Affordable GPU CI with Modal

[![CI testing](https://github.com/Borda/affordable-GPU-CICD/actions/workflows/ci_testing.yml/badge.svg)](.github/workflows/ci_testing.yml) [![Modal GPU Tests](https://github.com/Borda/affordable-GPU-CICD/actions/workflows/run-gpu-tests.yml/badge.svg)](.github/workflows/run-gpu-tests.yml) [![license](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE) [![pre-commit.ci status](https://results.pre-commit.ci/badge/github/Borda/affordable-GPU-CICD/main.svg)](https://results.pre-commit.ci/latest/github/Borda/affordable-GPU-CICD/main)

> **This repository is being rebuilt** from a template into a shared workflow that projects call. The [roadmap](https://github.com/Borda/affordable-GPU-CICD/issues/6) shows the plan. Until it is released, use the [last version of the template](https://github.com/Borda/affordable-GPU-CICD/tree/961bf6d75e37a5da62faaa1314b2ebcdba1400de).

Run your GPU tests on real NVIDIA hardware through [Modal](https://modal.com), started from GitHub Actions. A GPU is rented only while the tests run, so there is no idle runner to pay for.

![A label, a push to main or a manual run starts GitHub Actions, which runs pytest on a Modal GPU and reports back](docs/assets/how-it-works.svg)

Add the `gpu-tests` label to a pull request and the results come back as a comment:

![Pull-request comment with GPU test results](docs/assets/gh-comment-modal.webp)

## Quick start

1. Get the files from the [last version of the template](https://github.com/Borda/affordable-GPU-CICD/tree/961bf6d75e37a5da62faaa1314b2ebcdba1400de), as described in [Setup](docs/setup.md#get-the-files).
2. Add `MODAL_TOKEN_ID` and `MODAL_TOKEN_SECRET` as repository secrets.
3. Create a `gpu-tests` label and add it to a pull request from a branch in your repository.

## Documentation

- [Setup](docs/setup.md): files, project requirements, credentials and cost.
- [Workflows](docs/workflows.md): triggers, inputs and the security model.
- [Modal runner](docs/runner.md): local runs, adapting the image and troubleshooting.

## Contributing

Ideas, fixes and stories about how you adapted the template are welcome as [issues](https://github.com/Borda/affordable-GPU-CICD/issues) or pull requests. The [contributing guide](.github/CONTRIBUTING.md) explains the setup and the rules, and the [security policy](.github/SECURITY.md) explains how to report a vulnerability.

## License

[Apache 2.0](LICENSE). A link back to this repository is appreciated but not required.
