from abc import ABC, abstractmethod
from typing import Any, ClassVar

from pydantic import BaseModel, Field

from agentic_factory.step.llm.contract import LlmCall
from agentic_factory.tokens import Tokens


class LlmReply(BaseModel):
    """What a model sent back: its text, the object when a schema asked for
    one, and what it billed."""

    text: str = ""
    output: dict[str, Any] | None = None
    tokens: Tokens = Field(default_factory=Tokens)
    cost_usd: float = 0.0


class LlmClient(ABC):
    """One subclass per CLI: how to make it send one request with no tools,
    and read the answer back. Raises a `JobFailed` subclass when there is
    no answer."""

    default_model: ClassVar[str] = ""

    @abstractmethod
    async def complete(self, call: LlmCall, workdir: str) -> LlmReply:
        """`call.model` is already set; the engine fills the default."""
