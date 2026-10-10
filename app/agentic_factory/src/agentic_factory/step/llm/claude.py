import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from agentic_factory.failure import BadOutput, ProviderError
from agentic_factory.settings.load import settings
from agentic_factory.step.llm.client import LlmClient, LlmReply
from agentic_factory.step.llm.contract import LlmCall
from agentic_factory.step.llm.process import run_once
from agentic_factory.tokens import Tokens


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0


class Result(BaseModel):
    """The one JSON object `claude -p --output-format json` prints at the end."""

    model_config = ConfigDict(extra="ignore")

    is_error: bool = False
    subtype: str = ""
    result: str = ""
    structured_output: dict[str, Any] | None = None
    usage: Usage = Field(default_factory=Usage)
    total_cost_usd: float = 0.0
    num_turns: int = 0


class ClaudeLlm(LlmClient):
    """`claude -p` as a plain model call. `--tools ""` is what makes it one
    request: with no tool to call the model answers and stops (`--max-turns`
    alone only cuts a loop short). `--system-prompt` replaces Claude Code's
    own prompt (about 35k tokens of it) with ours, `--strict-mcp-config`
    keeps the user's MCP servers out, `--json-schema` makes the model emit
    the object as `structured_output`, which takes it a second turn.
    Needs the subscription login `claude` already has; no key."""

    default_model = settings.step.llm.claude.default_model

    def command(self, call: LlmCall) -> list[str]:
        """The prompt right after `-p`: the flags after it take values of their own."""
        cfg = settings.step.llm.claude
        argv = ["claude", "-p", call.prompt, "--tools", ""]
        argv += ["--max-turns", str(cfg.schema_turns if call.output_schema else 1)]
        argv += ["--strict-mcp-config", "--output-format", "json", "--model", call.model]
        argv += ["--system-prompt", call.system_prompt or settings.step.llm.system_prompt]
        if call.output_schema is not None:
            argv += ["--json-schema", json.dumps(call.output_schema)]
        return argv

    async def complete(self, call: LlmCall, workdir: str) -> LlmReply:
        stdout = await run_once(self.command(call), workdir, call.timeout_sec)
        return self.parse(stdout, call)

    def parse(self, stdout: str, call: LlmCall) -> LlmReply:
        """The reply from claude's result object. An error result is the
        provider's failure; a schema answered with no object is a bad output."""
        clip = settings.job.error_clip_chars
        try:
            result = Result.model_validate_json(stdout)
        except ValidationError:
            raise ProviderError(
                f"claude printed no result object: {stdout.strip()[:clip]}"
            ) from None
        if result.is_error:
            raise ProviderError(f"claude {result.subtype or 'error'}: {result.result[:clip]}")
        if call.output_schema is not None and result.structured_output is None:
            raise BadOutput(f"no structured output; claude said: {result.result[:clip]}")
        return LlmReply(
            text=result.result,
            output=result.structured_output,
            tokens=_to_tokens(result.usage),
            cost_usd=result.total_cost_usd,
        )


def _to_tokens(usage: Usage) -> Tokens:
    return Tokens(
        input=usage.input_tokens,
        output=usage.output_tokens,
        cache_read=usage.cache_read_input_tokens,
        cache_write=usage.cache_creation_input_tokens,
    )
