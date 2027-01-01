"""Tests of the package itself."""

from importlib.metadata import version

import frugal_jobs


def test_installed_version_is_the_one_in_the_code() -> None:
    assert version("frugal-jobs") == frugal_jobs.__version__
