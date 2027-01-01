# Affordable GPU CI

!!! warning "This repository is being rebuilt"

    It will change from a template into a shared workflow that projects call. The [roadmap](https://github.com/Borda/affordable-GPU-CICD/issues/6) shows the plan. Until it is released, these pages describe the [last version of the template](https://github.com/Borda/affordable-GPU-CICD/tree/cb5f304a746da6babb573b8da841a25562035eae).

Run your project's GPU tests on real NVIDIA hardware through [Modal](https://modal.com), started from GitHub Actions. A GPU is rented only while the tests run, so there is no idle runner to pay for.

![A label, a push to main or a manual run starts GitHub Actions, which runs pytest on a Modal GPU and reports back](assets/how-it-works.svg)

Add the `gpu-tests` label to a pull request and the results come back as a comment:

![Pull-request comment with GPU test results](assets/gh-comment-modal.webp)

## Where to go next

- [Setup](setup.md): files, project requirements, credentials and cost.
- [Workflows](workflows.md): triggers, inputs and the security model.
- [Modal runner](runner.md): local runs, adapting the image and troubleshooting.
