import sys
from pathlib import Path

import pytest

from agentic_factory.failure import CoderNotFound, ProviderError, TimedOut
from agentic_factory.step.llm.process import run_once

PY = sys.executable


async def test_stdout_comes_back_at_exit_zero(tmp_path: Path) -> None:
    argv = [PY, "-c", "import os; print('hi', os.environ['AF_EXTRA'])"]
    found = await run_once(argv, str(tmp_path), 10, {"AF_EXTRA": "there"})
    assert found == "hi there\n"


async def test_a_non_zero_exit_is_the_providers_failure_with_its_stderr(tmp_path: Path) -> None:
    argv = [PY, "-c", "import sys; sys.stderr.write('boom'); sys.exit(3)"]
    with pytest.raises(ProviderError, match="exited 3: boom"):
        await run_once(argv, str(tmp_path), 10)


async def test_a_non_zero_exit_with_a_quiet_stderr_shows_the_stdout(tmp_path: Path) -> None:
    argv = [PY, "-c", "print('said on stdout'); raise SystemExit(1)"]
    with pytest.raises(ProviderError, match="said on stdout"):
        await run_once(argv, str(tmp_path), 10)


async def test_a_run_past_the_timeout_is_killed(tmp_path: Path) -> None:
    argv = [PY, "-c", "import time; time.sleep(30)"]
    with pytest.raises(TimedOut, match="exceeded 0.2s"):
        await run_once(argv, str(tmp_path), 0.2)


async def test_a_missing_command_is_final(tmp_path: Path) -> None:
    with pytest.raises(CoderNotFound):
        await run_once(["no-such-cli-af"], str(tmp_path), 10)
