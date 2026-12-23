import asyncio
import contextlib
import os
import signal
from asyncio.subprocess import Process

from agentic_factory.settings.load import settings


async def kill_process(proc: Process, wait_sec: float) -> None:
    """Kill the process with everything it started (it leads its own process
    group, see `start_process`), then wait for it to be reaped, at most
    `wait_sec`. Nothing when it has already exited.

    SIGTERM first, so a coder can stop the children it started in groups of
    their own (agy does, and exits in about half a second), and `stop_wait_sec`
    to do it in; then SIGKILL to the group always, also when the coder has
    exited meanwhile, because a child in the group may have ignored the
    SIGTERM. A cancellation while waiting still ends in SIGKILL."""
    if proc.returncode is not None:
        return
    try:
        _signal_group(proc, signal.SIGTERM)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(proc.wait(), settings.job.stop_wait_sec)
    except asyncio.CancelledError:
        _signal_group(proc, signal.SIGKILL)
        raise
    _signal_group(proc, signal.SIGKILL)
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(proc.wait(), wait_sec)


def _signal_group(proc: Process, signum: signal.Signals) -> None:
    """`signum` to the coder's whole process group; nothing when it is gone."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signum)
