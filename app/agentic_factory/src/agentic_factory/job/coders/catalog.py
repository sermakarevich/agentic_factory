from agentic_factory.job.coders.agy.harness import AgyHarness
from agentic_factory.job.coders.claude.harness import ClaudeHarness
from agentic_factory.job.coders.codex.harness import CodexHarness
from agentic_factory.job.coders.harness import Harness
from agentic_factory.job.coders.opencode.harness import OpencodeHarness
from agentic_factory.job.coders.pi.harness import PiHarness

HARNESSES: dict[str, type[Harness]] = {
    "agy": AgyHarness,
    "claude": ClaudeHarness,
    "codex": CodexHarness,
    "opencode": OpencodeHarness,
    "pi": PiHarness,
}


def harness_for(provider: str) -> Harness:
    try:
        return HARNESSES[provider]()
    except KeyError:
        known = ", ".join(sorted(HARNESSES))
        raise ValueError(f"unknown provider {provider!r}; known: {known}") from None
