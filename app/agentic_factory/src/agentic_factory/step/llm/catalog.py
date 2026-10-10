from agentic_factory.step.llm.claude import ClaudeLlm
from agentic_factory.step.llm.client import LlmClient
from agentic_factory.step.llm.opencode import OpencodeLlm

LLMS: dict[str, type[LlmClient]] = {"claude": ClaudeLlm, "opencode": OpencodeLlm}


def llm_for(provider: str) -> LlmClient:
    """The named llm client; nothing to configure, the CLIs hold their logins."""
    try:
        return LLMS[provider]()
    except KeyError:
        raise ValueError(f"unknown llm provider {provider!r}; one of {sorted(LLMS)}") from None
