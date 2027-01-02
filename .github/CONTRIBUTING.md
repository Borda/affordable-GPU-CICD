# Contributing

Any help or suggestions are welcome, whatever your experience. Please follow our [Code of Conduct](https://github.com/Borda/.github/blob/main/.github/CODE_OF_CONDUCT.md).

- **Questions, bugs and feature requests**: open an [issue](https://github.com/Borda/affordable-GPU-CICD/issues).
- **Security problems**: report them privately, as the [security policy](SECURITY.md) says, never in a public issue.
- **Typos and small documentation fixes**: open a pull request directly.

This guide is the master document for the project rules. [AGENTS.md](../AGENTS.md) repeats the main ones as one line each for coding agents: change a rule here first, then its line there. Configuration files (`pyproject.toml`, `.pre-commit-config.yaml`, `.github/workflows/`) outrank both guides. If they disagree, trust the configuration and tell us.

## Development setup

You need [uv](https://docs.astral.sh/uv/) and Python 3.11 or newer. You do not need a GPU or an account at a provider.

```bash
uv venv && uv pip install -e . --group tests  # setup
uv run --no-sync pytest                       # tests and doctests, no GPU
uvx pre-commit install                        # lint and format on every commit
uvx pre-commit run --all-files                # the same by hand
```

The example is a project of its own and is tested in its own environment:

```bash
cd examples/python
uv venv && uv pip install -e . --group tests && uv run --no-sync pytest
```

## Project structure

| Path                 | Content                                                            |
| -------------------- | ------------------------------------------------------------------ |
| `src/frugal_jobs/`   | the `frugal-jobs` package, the tool behind the shared workflow     |
| `.modal/`            | the runner of the old template, used until the shared one is ready |
| `.github/workflows/` | CI, the docs site and the GPU workflows                            |
| `examples/`          | small projects to copy from, each with its own tests               |
| `tests/`             | tests of the package and of the old runner, all without a GPU      |
| `docs/`              | pages of the documentation site; `mkdocs.yml` holds the navigation |

## GPU runs cost money

- **Your pull request does not start a GPU run.** A maintainer reads the code first. For a branch of this repository they then add the `gpu-tests` label, and every new push needs the label again. The label does nothing on a pull request from a fork: there the maintainer first pushes the reviewed code to a branch here.
- **Say in the pull request when a change needs a GPU run**, and what the run should prove. Changes to the runner, to the machine image, to a GPU workflow or to how `frugal-jobs` rents, uses and removes a machine always need one. Mocks prove that a call is valid, but not what the provider does with it.
- **Every push to `main` starts a GPU run**, so a merge costs a little, too.
- **You can test in your own account.** [Modal runner](../docs/runner.md#run-it-locally) explains how to start a run from your computer. Each run costs money.

## Reporting bugs

1. Search the existing issues first.
2. Give the smallest workflow, inputs or command that show the problem.
3. Name the provider, the kind of GPU, and the version, tag or commit you use.
4. Say what you expected and what happened, with a link to the run or the full error message.

Remove keys and private data from logs before you share them.

## Fixing bugs

1. Reproduce the bug.
2. Write a test that fails because of it.
3. Fix the cause until the test passes, and keep the change to that bug.
4. Run the whole test suite.

## Proposing features

Open an issue and wait for a maintainer to agree before you write the code; a feature without that agreement may be declined. Describe the problem, who has it, and the smallest change that would solve it. A new provider is a feature, too.

A feature comes with its documentation and with tests for the normal case, for the errors it can raise, and for the edge cases a user can really meet, such as a machine that disappears or a GPU that is never free.

## Branch names

Use `<type>/<issue number>-<description>`, and leave the number out when there is no issue. The types are `fix`, `feat`, `docs`, `refactor`, `test`, `ci` and `chore`, for example `fix/123-lost-log` or `docs/trim-readme`.

## Pull requests

- **One pull request, one logical change.** Split large work into parts that can be reviewed on their own.
- **A refactor changes the source or the tests, not both**, so that the unchanged side proves the other. The exception is a bug it uncovers: fix it with a test that fails without the fix, and describe it.
- **Existing assertions change only when that behavior is what the pull request changes.**
- **Link the issue** with `Fixes #123`, or `Relates to #123` when it should stay open.
- **Update the documentation** that describes what you changed, see [Documentation](#documentation).
- **Say what you did not test.**
- **Never commit secrets**, such as the keys of a provider or `.env` files.

If you cannot finish a pull request, say so, and somebody else can take it over.

### Review findings

A finding, from a person or a tool, is a claim to check and not an order.

1. Reproduce it, and ask whether a real project would meet that case.
2. Fix it when it is plausible, together with its siblings. Otherwise document the limit, or decline it with a reason in the thread.
3. Compare with the base branch afterwards, because fixes add defects, too.

**Stop after the second round.** When it still finds new cases in the same area, land the simple part and document the rest as a limit. Always fix before the merge: a security problem, lost results, a machine that could keep running and cost money, and a fault that the pull request itself added. This rule wins over the review loop of any outside tool or agent setup.

## Coding standards

Prefer the simplest change that solves the real case.

- **Type hints and a docstring** on every function in `src/`. Use Google style sections (`Args:`, `Returns:`, `Raises:`) where the signature does not say enough.
- **Comments say why**, not what: a hidden constraint, a workaround, a choice that looks odd. After a change, correct the comments around it that describe the old behavior.
- **Catch specific exceptions**, never with a bare `except:`. A last-resort `except Exception` needs a comment with its reason.
- **Do not add a helper for one line with one caller**, unless it guards a rule that is easy to get wrong. Look first for an existing function that a small change would let cover both cases.
- **Use what our packages already offer** before you write your own code: `jsonargparse` for options, their types and their help, `rich` for the terminal. Where own code stays, a comment says what the package cannot do.
- **Do not leave code that only tests use.**
- **A new option or branch needs a user** who can really meet that case. Nothing is built for later.
- **Fail with a clear message.** No silent fallback, and no retry without a failure that really happened. A check that cannot judge its input must not say "passed".

These rules protect the people who use this project:

- **The new tool works for any language.** The tested project may use Rust or anything else, so `src/frugal_jobs/` never expects Python files, `pytest` or a `pyproject.toml` in it. Only the old template in `.modal/` is for Python projects.
- **Every rented machine ends**, also when the program that started it is killed. Each one has a time limit that the provider enforces.
- **Clean-up touches only what belongs to the same project.** Users may have other machines and data in the same account.
- **Never print a key**, nor the text of an exception that may carry one.
- **Treat what comes from outside as untrusted**: code of a pull request, workflow inputs, and everything a machine prints or sends back, also file names.
- **In workflows, pass values to a script through `env`**, not with `${{ }}` inside `run`, and ask for the lowest permissions that work.
- **Pin outside actions to a full commit**, with the version in a comment behind it.
- **A new runtime dependency needs agreement first.**
- **Pin every dependency to one version** in `pyproject.toml`. There is no lock file in the repository. The examples are free of this, because they are made to be copied.
- **The package of a provider is an extra of its own**, such as `frugal-jobs[modal]`. Import it only when it is used, and name the missing extra in the error message.

## Writing tests

- **Each test checks one behavior**, with only the setup it needs.
- **Test behavior at run time.** Run the code, the script or the command and assert what it does. Do not add a test that only reads a file and repeats what is written there.
- **Assert the result a user relies on.** A test that only checks that nothing crashed also passes for code that did nothing.
- **Cover real or plausible cases**, not a branch for its own sake. If no user can reach a branch, delete the branch.
- **Merge similar tests with parametrization.** Before you add a test, look for one that a new `pytest.param(..., id="...")` would extend.
- **Replace only what is outside**: the provider, the GPU and the network. No test rents a machine or needs a key.
- **Build mocks from the real class**, with `create_autospec(..., spec_set=True)`, and use the real data classes of a package where it has them. A class that only imitates the real one still passes after the package has changed. `create_autospec` does not check the arguments of functions that a package wraps, as Modal does; `_mock_of` in `tests/providers/test_modal.py` checks them, too.
- **A stand-in for our own interface is a subclass of it**, such as `LocalProvider(Provider)`.
- **Start the name of a helper function with `_`**, such as `_machine()`, so that it cannot be taken for a test or a fixture. Fixtures keep plain names, because tests ask for them by name. Functions inside another function need no `_`.
- **Import at the top of the file**, not inside a test.

## Documentation

`README.md` is a short entry point; the details live in `docs/`. Link to them instead of copying long passages. Update these together with the code:

| Change                                 | Update                                                                                    |
| -------------------------------------- | ----------------------------------------------------------------------------------------- |
| input, default or name of a workflow   | `docs/workflows.md`                                                                       |
| runner or machine image                | `docs/runner.md`                                                                          |
| keys, labels or first steps            | `docs/setup.md`                                                                           |
| order of the steps                     | `docs/assets/how-it-works.svg`                                                            |
| file or folder added, moved or removed | [Project structure](#project-structure), and every page or guide that names the old place |

- **Write plain English**: short sentences, sentence case in headings, and only claims that the code backs.
- **Link to files of this repository with relative paths.** In `docs/`, link to another page the same way.
- **Add a new page to `nav` in `mkdocs.yml`.** When you move or rename a page or a heading, fix every link to it.

```bash
uv run --only-group docs mkdocs serve           # preview
uv run --only-group docs mkdocs build --strict  # the check that CI runs
```

## Reviewing pull requests

Anyone may review. Check the behavior first, then the tests and the documentation, and back each finding with a case that fails. Coding agents follow the [code review skill](skills/code-review/SKILL.md).
