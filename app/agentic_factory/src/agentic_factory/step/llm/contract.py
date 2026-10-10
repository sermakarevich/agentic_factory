from typing import Any

from pydantic import BaseModel, Field, ValidationError

from agentic_factory.failure import BadOutput
from agentic_factory.settings.load import settings
from agentic_factory.tokens import Tokens

Schema = dict[str, Any]


class LlmCall(BaseModel):
    """One request to a model and nothing more: a prompt in, text or a JSON
    object out. The building block for every "ask a model once" step, and
    for a harness of one's own: a loop of these with tools is an agent."""

    provider: str = Field(
        default_factory=lambda: settings.step.llm.provider,
        description="Whose subscription answers: claude | opencode.",
    )
    prompt: str = Field(min_length=1)
    system_prompt: str = Field(
        default="", description="Replaces the CLI's own system prompt; empty = the step's default."
    )
    model: str = Field(default="", description="Empty = the provider's default for llm calls.")
    output_schema: Schema | None = Field(
        default=None,
        description="JSON schema (an object) the reply must match; the result then has `output`.",
    )
    workdir: str = Field(default="", description="Where the CLI runs; empty = the step's folder.")
    timeout_sec: int = Field(default_factory=lambda: settings.step.llm.timeout_sec)

    @classmethod
    def for_output(cls, shape: type[BaseModel], **fields: Any) -> "LlmCall":
        """A call whose reply must fit the pydantic model; `result.parsed(shape)` reads it."""
        return cls(output_schema=shape.model_json_schema(), **fields)


class LlmResult(BaseModel):
    """What the model said, as text and (with a schema) as the object, with the bill."""

    text: str = ""
    output: dict[str, Any] | None = Field(
        default=None, description="The object matching the call's schema; None without one."
    )
    model: str
    tokens: Tokens = Field(default_factory=Tokens)
    cost_usd: float = 0.0
    duration_sec: float = 0.0

    def parsed[M: BaseModel](self, shape: type[M]) -> M:
        """The output as the pydantic model the call was made for; a mismatch is a bad output."""
        if self.output is None:
            raise BadOutput("the call brought no structured output")
        try:
            return shape.model_validate(self.output)
        except ValidationError as error:
            raise BadOutput(f"the output is not a {shape.__name__}: {error}") from None
