import asyncio
from collections.abc import Mapping

from agentic_factory.failure import ProviderError, TimedOut
from agentic_factory.job.process.kill import kill_process
from agentic_factory.job.process.spawn import start_process
from agentic_factory.job.process.tail import tail_of
from agentic_factory.settings.load import settings


async def run_once(
    argv: list[str], workdir: str, timeout_sec: float, extra_env: Mapping[str, str] | None = None
) -> str:
    """A CLI run to its end; its stdout. `TimedOut` past `timeout_sec` (the
    process and its children killed), `ProviderError` on a non-zero exit
    with the tail of what it printed, `CoderNotFound` when not installed."""
    proc = await start_process(argv, workdir, extra_env=extra_env)
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout_sec)
    except TimeoutError:
        await kill_process(proc, settings.job.exit_wait_sec)
        raise TimedOut(f"{argv[0]} exceeded {timeout_sec}s") from None
    if proc.returncode != 0:
        said = tail_of(stderr) or tail_of(stdout)
        raise ProviderError(f"{argv[0]} exited {proc.returncode}: {said}")
    return stdout.decode(errors="replace")
