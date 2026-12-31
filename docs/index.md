# Affordable GPU CI

Run your project's GPU tests on real NVIDIA hardware through [Modal](https://modal.com), started from GitHub Actions. A GPU is rented only while the tests run, so there is no idle runner to pay for.

Add the `gpu-tests` label to a pull request and the results come back as a comment:

![Pull-request comment with GPU test results](assets/gh-comment-modal.webp)

## How it works

```mermaid
flowchart LR
    label["gpu-tests label"] --> actions["GitHub Actions"]
    push["push to main"] --> actions
    manual["manual dispatch"] --> actions
    actions --> modal["pytest on a Modal GPU"]
    modal --> log["log artifact"]
    log -->|label runs only| comment["PR comment"]
```

## Where to go next

- [Setup](setup.md): copy the files, add the secrets and start a run.
- [Workflows](workflows.md): triggers, inputs and the security model.
- [Modal runner](runner.md): local runs and adapting the container image.
