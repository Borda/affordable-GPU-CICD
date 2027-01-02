"""The settings of one job and the rules for valid values."""

import math
import re
from dataclasses import dataclass

#: GitHub ends any job after 6 hours, so waiting and working together must stay below that.
MAX_MINUTES = 345


class SettingError(ValueError):
    """A setting has a value that cannot work. The message names the setting, the value and what is valid."""


def _require(valid: bool, setting: str, value: object, expected: str) -> None:
    """Raise an error that a user can act on, unless the value is valid."""
    if not valid:
        raise SettingError(f"{setting}: {value!r} is not valid. Expected {expected}.")


def split_list(text: str) -> tuple[str, ...]:
    """Split a list setting, which uses commas or one item per line.

    Examples:
        >>> split_list("L4, A10")
        ('L4', 'A10')
    """
    return tuple(item.strip() for item in re.split(r"[,\n]", text) if item.strip())


@dataclass(frozen=True, kw_only=True)
class Settings:
    """Everything a project can choose for one job.

    Examples:
        >>> Settings(run="pytest", gpu="L4, A10").gpus
        ('L4', 'A10')
    """

    run: str
    name: str = "job"
    install: str = ""
    setup: str = ""
    image: str = ""
    python: str = "3.12"
    gpu: str = "L4, A10"
    gpu_count: int = 1
    cpu: float = 4.0
    memory: float = 16.0
    timeout: int = 60
    start_timeout: int = 15
    args: str = ""
    modal_environment: str = ""

    def __post_init__(self) -> None:
        """Refuse values that could only fail later, on a machine that already costs money."""
        _require(bool(self.run.strip()), "run", self.run, "at least one command")
        _require(bool(self.name.strip()), "name", self.name, "a name")
        _require(not re.search(r"\s", self.image), "image", self.image, "the address of one public Docker image")
        _require(bool(re.fullmatch(r"3\.\d{1,2}", self.python)), "python", self.python, "a version such as 3.12")
        known_form = all(re.fullmatch(r"[A-Za-z0-9-]+", gpu) for gpu in self.gpus)
        _require(bool(self.gpus) and known_form, "gpu", self.gpu, "GPU names separated by commas, such as L4, A10")
        _require(self.gpu_count >= 1, "gpu-count", self.gpu_count, "1 or more")
        _require(0 < self.cpu < math.inf, "cpu", self.cpu, "more than 0 cores")
        _require(0 < self.memory < math.inf, "memory", self.memory, "more than 0 GB")
        _require(self.timeout >= 1, "timeout", self.timeout, "at least 1 minute")
        _require(self.start_timeout >= 1, "start-timeout", self.start_timeout, "at least 1 minute")
        total = self.timeout + self.start_timeout
        _require(total <= MAX_MINUTES, "timeout plus start-timeout", total, f"at most {MAX_MINUTES} minutes")

    @property
    def gpus(self) -> tuple[str, ...]:
        """The GPU names, in order of preference."""
        return split_list(self.gpu)
