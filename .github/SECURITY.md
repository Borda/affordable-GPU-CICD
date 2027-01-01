# Security policy

## Supported versions

Security fixes go into the newest version. If you use a workflow of this repository pinned to a tag or a commit, move the pin to get a fix. If you copied the template, copy the changed files again.

## Reporting a vulnerability

**Please do not report a vulnerability in a public issue or pull request.** Use one of these private ways:

1. An email to the maintainer at j.borovec+github@gmail.com, with `affordable-GPU-CICD security` in the subject.
2. The **Report a vulnerability** button on the [Security tab](https://github.com/Borda/affordable-GPU-CICD/security), if it is shown there.

Please include:

- what an attacker could do, and what they need for it
- the steps, workflow or command that show the problem
- the affected version, tag or commit
- a suggested fix, if you have one

Leave out real keys and private data. If a key was exposed, revoke it at the provider first.

This is a spare-time project, so there is no guaranteed response time. We will confirm your report, keep you informed about the fix, and credit you unless you prefer otherwise.

## What matters most here

- a key of a provider that ends up in a log, in a saved file, on the rented machine, or in code from a fork
- code of a pull request that runs on a GPU, or next to the keys, without a maintainer's approval
- output or files of a rented machine that run commands on GitHub or write outside their folder
- a file of the computer that starts a job being sent to the machine although the project does not track it
- a machine that keeps running and costs money, or a clean-up that removes what belongs to somebody else

## Using it safely

- Read the code of a pull request before you add the `gpu-tests` label. The label runs that code on your account.
- Give CI its own account or workspace at the provider, with a spending limit where the provider has one.
- Keep the keys only in repository secrets or in your local environment.
