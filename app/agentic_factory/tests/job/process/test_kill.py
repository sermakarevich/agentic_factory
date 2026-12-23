import asyncio
import os
import sys
from pathlib import Path
from textwrap import dedent
from time import monotonic

import pytest

from agentic_factory.job.process.kill import kill_process
from agentic_factory.job.process.spawn import start_process
from agentic_factory.settings.load import settings


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


async def assert_dead(pid: int) -> None:
    """A killed child is reaped by init a moment after its signal lands."""
    for _ in range(100):
        if not alive(pid):
            return
        await asyncio.sleep(0.05)
    raise AssertionError(f"pid {pid} is still alive")


async def pid_in(path: Path) -> int:
    for _ in range(100):
        if path.exists() and path.read_text().strip():
            return int(path.read_text().strip())
        await asyncio.sleep(0.05)
    raise AssertionError("the coder never wrote the pid")


def write_coder(tmp_path: Path, code: str) -> Path:
    path = tmp_path / "coder.py"
    path.write_text(dedent(code))
    return path


@pytest.fixture
def stop_wait(monkeypatch: pytest.MonkeyPatch):
    """A short grace for the coder to stop its children, so no test waits seconds."""
    monkeypatch.setattr(settings.job, "stop_wait_sec", 1)
    return settings.job.stop_wait_sec


async def test_a_coder_stops_its_child_in_its_own_session_on_sigterm(
    tmp_path: Path, stop_wait: int
) -> None:
    """Like agy: the child runs in a session of its own (the kill cannot reach
    it), so the coder itself must stop it when it gets SIGTERM."""
    coder = write_coder(
        tmp_path,
        """
        import signal, subprocess, sys, time
        child = subprocess.Popen(["sleep", "60"], start_new_session=True)
        open(sys.argv[1], "w").write(str(child.pid))
        def stop(signum, frame):
            child.terminate()
            child.wait(timeout=5)
            sys.exit(0)
        signal.signal(signal.SIGTERM, stop)
        while True:
            time.sleep(0.05)
        """,
    )
    pid_file = tmp_path / "child.pid"
    proc = await start_process([sys.executable, str(coder), str(pid_file)], str(tmp_path))
    try:
        child_pid = await pid_in(pid_file)
        assert alive(child_pid)
        started = monotonic()
        await kill_process(proc, wait_sec=2)
        assert monotonic() - started < 1 + 2  # within the grace and the final wait
    finally:
        if proc.returncode is None:
            await kill_process(proc, wait_sec=2)
    assert proc.returncode is not None
    await assert_dead(child_pid)


async def test_a_child_ignoring_sigterm_is_killed_after_the_coder_exits(
    tmp_path: Path, stop_wait: int
) -> None:
    """The coder exits on SIGTERM leaving its child (in its group, ignoring
    SIGTERM) behind: the SIGKILL that always follows still gets it."""
    coder = write_coder(
        tmp_path,
        """
        import signal, subprocess, sys, time
        child_code = (
            "import signal, sys, time;"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN);"
            "open(sys.argv[1], 'w').write(str(__import__('os').getpid()));"
            "time.sleep(60)"
        )
        subprocess.Popen([sys.executable, "-c", child_code, sys.argv[1]])
        signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(0))
        while True:
            time.sleep(0.05)
        """,
    )
    pid_file = tmp_path / "child.pid"
    proc = await start_process([sys.executable, str(coder), str(pid_file)], str(tmp_path))
    try:
        child_pid = await pid_in(pid_file)
        assert alive(child_pid)
        started = monotonic()
        await kill_process(proc, wait_sec=2)
        assert monotonic() - started < 1 + 2
    finally:
        if proc.returncode is None:
            await kill_process(proc, wait_sec=2)
    assert proc.returncode is not None
    await assert_dead(child_pid)


async def test_a_cancelled_kill_still_sends_sigkill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancelling while the coder gets its grace to stop ends in SIGKILL at
    once, not in waiting the grace out: this coder ignores SIGTERM."""
    monkeypatch.setattr(settings.job, "stop_wait_sec", 30)
    coder = write_coder(
        tmp_path,
        """
        import signal, sys, time
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        open(sys.argv[1], "w").write("ready")
        while True:
            time.sleep(0.05)
        """,
    )
    ready = tmp_path / "ready"
    proc = await start_process([sys.executable, str(coder), str(ready)], str(tmp_path))
    try:
        for _ in range(100):
            if ready.exists():
                break
            await asyncio.sleep(0.05)
        task = asyncio.create_task(kill_process(proc, wait_sec=2))
        await asyncio.sleep(0.2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(proc.wait(), timeout=2)
    finally:
        if proc.returncode is None:
            await kill_process(proc, wait_sec=2)
    assert proc.returncode is not None
