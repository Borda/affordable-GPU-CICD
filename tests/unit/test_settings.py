"""Tests of the settings of a job."""

import pytest

from frugal_jobs.settings import SettingError, Settings


@pytest.mark.parametrize("text", ["L4, A10", "L4\nA10\n", "L4,A10,"])
def test_gpu_list_accepts_commas_and_lines(text: str) -> None:
    """A list keeps its order, whichever way it is written."""
    assert Settings(run="pytest", gpu=text).gpus == ("L4", "A10")


@pytest.mark.parametrize(
    ("change", "name"),
    [
        pytest.param({"run": " "}, "run", id="nothing-to-run"),
        pytest.param({"gpu": ""}, "gpu", id="no-gpu"),
        pytest.param({"gpu": "L4:2"}, "gpu", id="count-in-gpu-name"),
        pytest.param({"gpu_count": 0}, "gpu-count", id="zero-gpus"),
        pytest.param({"python": "3.12.1"}, "python", id="exact-python"),
        pytest.param({"cpu": 0}, "cpu", id="no-cpu"),
        pytest.param({"cpu": float("nan")}, "cpu", id="cpu-not-a-number"),
        pytest.param({"cpu": float("inf")}, "cpu", id="endless-cpu"),
        pytest.param({"memory": float("inf")}, "memory", id="endless-memory"),
        pytest.param({"memory": -1}, "memory", id="negative-memory"),
        pytest.param({"timeout": 0}, "timeout", id="no-time"),
        pytest.param({"timeout": 340}, "timeout plus start-timeout", id="longer-than-github-allows"),
        pytest.param({"image": "two images"}, "image", id="space-in-image"),
    ],
)
def test_refuses_value_that_cannot_work(change: dict[str, object], name: str) -> None:
    """The message starts with the setting, before any machine is rented."""
    with pytest.raises(SettingError, match=rf"^{name}: "):
        Settings(**{"run": "pytest", **change})
