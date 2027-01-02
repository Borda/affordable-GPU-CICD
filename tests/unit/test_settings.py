"""Tests of the settings of a job, as the command line reads them."""

import pytest

from frugal_jobs import cli
from frugal_jobs.settings import SettingError, Settings


@pytest.mark.parametrize(
    ("option", "value"),
    [
        pytest.param("--run", " \n", id="nothing-to-run"),
        pytest.param("--name", "", id="no-name"),
        pytest.param("--gpu", "", id="no-gpu"),
        pytest.param("--gpu", "L4:2", id="count-in-gpu-name"),
        pytest.param("--gpu", "L4 A10", id="no-comma-between-gpus"),
        pytest.param("--gpu-count", "0", id="zero-gpus"),
        pytest.param("--python", "3.12.1", id="exact-python"),
        pytest.param("--python", "3.12\n", id="line-end-in-python"),
        pytest.param("--cpu", "0", id="no-cpu"),
        pytest.param("--cpu", "nan", id="cpu-not-a-number"),
        pytest.param("--cpu", "inf", id="endless-cpu"),
        pytest.param("--memory", "inf", id="endless-memory"),
        pytest.param("--memory", "-1", id="negative-memory"),
        pytest.param("--timeout", "0", id="no-time"),
        pytest.param("--start-timeout", "0", id="no-time-to-wait"),
        pytest.param("--image", "two images", id="space-in-image"),
    ],
)
def test_refuses_value_that_cannot_work(option: str, value: str, capsys: pytest.CaptureFixture[str]) -> None:
    """The message names the option, before any machine is rented."""
    with pytest.raises(SystemExit, match="2"):
        cli.main(["run", "--run", "pytest", f"{option}={value}"])
    assert f"command line argument {option}\n" in capsys.readouterr().err


def test_refuses_more_time_than_github_allows() -> None:
    """Waiting and working count together."""
    with pytest.raises(SettingError, match="^timeout plus start-timeout: 355 is not valid"):
        Settings(run="pytest", timeout=340)
