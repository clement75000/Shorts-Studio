import subprocess
import sys

import pytest

from shorts_studio import __version__
from shorts_studio.cli import main


def test_without_arguments_shows_the_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "usage: shorts-studio" in capsys.readouterr().out


def test_unknown_argument_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as error:
        main(["--unknown"])
    assert error.value.code == 2
    assert "--unknown" in capsys.readouterr().err


def test_app_starts_as_a_module() -> None:
    result = subprocess.run(  # noqa: S603 - fixed command, no outside input
        [sys.executable, "-m", "shorts_studio", "--version"],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert result.stdout.strip() == f"shorts-studio {__version__}"
