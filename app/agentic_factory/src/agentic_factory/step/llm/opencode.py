import json
from datetime import UTC, datetime
from typing import Any

from agentic_factory.failure import BadOutput, ProviderError
from agentic_factory.job.coders.decode import decoded_line
from agentic_factory.job.coders.opencode.harness import OpencodeHarness
from agentic_factory.job.coders.opencode.stream import Line, LineType, Reason, StepTokens
from agentic_factory.job.submission.check import schema_errors
from agentic_factory.settings.load import settings
from agentic_factory.step.llm.client import LlmClient, LlmReply
from agentic_factory.step.llm.contract import LlmCall, Schema
from agentic_factory.step.llm.process import run_once
from agentic_factory.tokens import Tokens, Usage

SCHEMA_ASK = (
    "Reply with one JSON object and nothing else: no words before or after it,"
    " no code fence. It must match this JSON schema:"
)


class OpencodeLlm(LlmClient):
    """`opencode run` as a plain model call. opencode has no flag to drop the
    tools or to set the system prompt: an agent carries both, so one is
    defined for the run in `OPENCODE_CONFIG_CONTENT` (merged into the user's
    config, for this process only) with every tool off and our prompt.

    There is no structured-output flag either: the schema goes into the
    prompt and the text is parsed and checked against it here.

    The last `step_finish` line is dropped at exit (the quirk the job
    harness documents), so when the stream carried no totals they are read
    back from the session's messages, as the job engine does."""

    default_model = settings.step.llm.opencode.default_model

    def command(self, call: LlmCall) -> list[str]:
        cfg = settings.step.llm.opencode
        argv = ["opencode", "run", "--standalone", "--format", "json"]
        argv += ["--agent", cfg.agent, "--model", call.model]
        return [*argv, prompt_of(call)]

    def environment(self, call: LlmCall) -> dict[str, str]:
        """The agent of the call: no tools, the call's system prompt."""
        agent = {
            "mode": "primary",
            "tools": {"*": False},
            "prompt": call.system_prompt or settings.step.llm.system_prompt,
        }
        config = {"agent": {settings.step.llm.opencode.agent: agent}}
        return {"OPENCODE_CONFIG_CONTENT": json.dumps(config)}

    async def complete(self, call: LlmCall, workdir: str) -> LlmReply:
        started = datetime.now(tz=UTC)
        argv, env = self.command(call), self.environment(call)
        stdout = await run_once(argv, workdir, call.timeout_sec, env)
        session_id, text, usage = self.parse(stdout)
        if usage is None:
            usage = await self._usage_read_back(session_id, workdir, started)
        return LlmReply(
            text=text,
            output=output_of(text, call.output_schema),
            tokens=usage.tokens,
            cost_usd=usage.cost_usd,
        )

    def parse(self, stdout: str) -> tuple[str, str, Usage | None]:
        """The session id, the text of every `text` line joined, and the totals
        of the `step_finish` lines; None when none arrived. An `error` line
        is the provider's failure."""
        session_id, text, usage = "", [], None
        for raw in stdout.splitlines():
            decoded = decoded_line(raw, Line)
            if decoded is None:
                continue
            line, _ = decoded
            session_id = session_id or line.session_id
            match line.type:
                case LineType.TEXT:
                    text.append(line.part.text)
                case LineType.STEP_FINISH:
                    step = Usage(tokens=_to_tokens(line.part.tokens), cost_usd=line.part.cost)
                    usage = (usage or Usage()) + step
                    _raise_if_length_reached(line.part.reason)
                case LineType.ERROR:
                    raise ProviderError(str(line.error)[: settings.job.error_clip_chars])
        return session_id, "".join(text), usage

    async def _usage_read_back(self, session_id: str, workdir: str, since: datetime) -> Usage:
        """The run's totals from opencode's own store; zeros when the session
        is not even known (nothing to read)."""
        if not session_id:
            return Usage()
        harness = OpencodeHarness()
        argv = harness.usage_command(session_id)
        listed = await run_once(argv, workdir, settings.job.usage_wait_sec)
        try:
            return harness.parse_usage(listed, since)
        except ValueError as error:
            raise ProviderError(str(error)) from None


def prompt_of(call: LlmCall) -> str:
    """The prompt, with the schema and how to answer it when there is one."""
    if call.output_schema is None:
        return call.prompt
    return f"{call.prompt}\n\n{SCHEMA_ASK}\n{json.dumps(call.output_schema)}"


def output_of(text: str, schema: Schema | None) -> dict[str, Any] | None:
    """The text as the object the schema asks for; None without a schema.
    A fence around the JSON is forgiven; anything else wrong is a bad output."""
    if schema is None:
        return None
    try:
        value = json.loads(unfenced(text))
    except json.JSONDecodeError as error:
        clip = settings.job.error_clip_chars
        raise BadOutput(f"not JSON ({error.msg}): {text.strip()[:clip]}") from None
    if not isinstance(value, dict):
        raise BadOutput("the output is not a JSON object")
    errors = schema_errors(value, schema)
    if errors:
        raise BadOutput("the output breaks the schema: " + "; ".join(errors))
    return value


def unfenced(text: str) -> str:
    """The text without a ```json fence around it, when the model added one."""
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    lines = stripped.splitlines()[1:]  # the opening fence, with or without a language
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines)


def _raise_if_length_reached(reason: str) -> None:
    if reason == Reason.LENGTH:
        raise BadOutput("the answer hit the model's length limit")


def _to_tokens(step: StepTokens) -> Tokens:
    return Tokens(
        input=step.input,
        output=step.output,
        cache_read=step.cache.read,
        cache_write=step.cache.write,
    )
