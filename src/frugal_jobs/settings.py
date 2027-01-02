"""The settings of one job and the rules for valid values."""

import math
import re
from dataclasses import dataclass
from typing import TypeAlias

from jsonargparse.typing import PositiveInt, restricted_number_type, restricted_string_type

#: GitHub ends any job after 6 hours, so waiting and working together must stay below that.
MAX_MINUTES = 345

# Checked by the command line. `mypy` cannot look into types that are made at run time.
Amount: TypeAlias = restricted_number_type("Amount", float, [(">", 0), ("<", math.inf)])  # type: ignore[valid-type]
NotBlank: TypeAlias = restricted_string_type("NotBlank", r"\s*\S")  # type: ignore[valid-type]
ImageAddress: TypeAlias = restricted_string_type("ImageAddress", r"\S*\Z")  # type: ignore[valid-type]
PythonVersion: TypeAlias = restricted_string_type("PythonVersion", r"3\.\d{1,2}\Z")  # type: ignore[valid-type]
#: Names separated by commas, or one on each line.
GpuNames: TypeAlias = restricted_string_type("GpuNames", r"\s*[A-Za-z0-9-]+(\s*[,\n]\s*[A-Za-z0-9-]+)*[\s,]*\Z")  # type: ignore[valid-type]


class SettingError(ValueError):
    """A setting has a value that cannot work. The message names the setting, the value and what is valid."""


@dataclass(frozen=True, kw_only=True)
class Settings:
    """Everything a project can choose for one job.

    The command line takes the options, their descriptions and the rules for valid values from here. It checks the
    types, so that a wrong value is refused before a machine costs money. Python itself does not check them.

    Attributes:
        run: commands to run; the job passes if they succeed
        name: name of the job, unique within one workflow run
        install: commands that install the project, before `run`
        setup: commands that prepare the image as root; kept between runs while they stay the same
        image: public Docker image to use instead of the default one with Python and uv
        python: Python version of the default image
        gpu: kinds of GPU, separated by commas, in order of preference
        gpu_count: number of GPUs
        cpu: most CPU cores that the job may use
        memory: most memory that the job may use, in GB
        timeout: minutes for `install` and `run` together
        start_timeout: minutes to wait for a GPU
        args: extra text for the commands, available as $FRUGAL_JOBS_ARGS
        modal_environment: environment of the Modal workspace; empty for its default

    Examples:
        >>> Settings(run="pytest", gpu="L4, A10").gpus
        ('L4', 'A10')
    """

    run: NotBlank
    name: NotBlank = "job"
    install: str = ""
    setup: str = ""
    image: ImageAddress = ""
    python: PythonVersion = "3.12"
    gpu: GpuNames = "L4, A10"
    gpu_count: PositiveInt = 1
    cpu: Amount = 4.0
    memory: Amount = 16.0
    timeout: PositiveInt = 60
    start_timeout: PositiveInt = 15
    args: str = ""
    modal_environment: str = ""

    def __post_init__(self) -> None:
        """Check the one rule that needs two settings."""
        total = self.timeout + self.start_timeout
        if total > MAX_MINUTES:
            raise SettingError(
                f"timeout plus start-timeout: {total} is not valid. Expected at most {MAX_MINUTES} minutes."
            )

    @property
    def gpus(self) -> tuple[str, ...]:
        """The GPU names, in order of preference."""
        return tuple(re.findall(r"[A-Za-z0-9-]+", self.gpu))
