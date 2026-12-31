import re
from datetime import UTC, datetime, timedelta
from typing import Any

from agentic_factory.event import Event, EventKind, ToolCall
from agentic_factory.failure import JobFailed, ProviderError, RateLimited, UnsupportedJobTools
from agentic_factory.job.coders.agy.stream import (
    Line,
    LineType,
    Result,
    StepState,
    StepType,
    StepUpdate,
    ToolInfo,
)
from agentic_factory.job.coders.agy.stream import (
    Usage as StepUsage,
)
from agentic_factory.job.coders.decode import decoded_line
from agentic_factory.job.coders.harness import Harness
from agentic_factory.job.coders.turn import Turn
from agentic_factory.job.contract import Job
from agentic_factory.settings.load import settings
from agentic_factory.tokens import Tokens

AUTO_COMPACT_ENV = "AGY_CLI_AUTO_COMPACT_OVERRIDE"  # agy's own compaction threshold, in tokens

_QUOTA_WORDS = ("resource_exhausted", "quota", "429", "rate limit", "exhausted your capacity")
# When a quota lifts, as a Go duration (150ms, 58.2s, 44m27s, 2h15m30s).
_RESET_AFTER = re.compile(
    r"resets?\s+(?:in|after)\s+((?:\d+(?:\.\d+)?(?:ns|us|µs|μs|ms|s|m|h))+)", re.IGNORECASE
)
_DURATION_PART = re.compile(r"(\d+(?:\.\d+)?)(ns|us|µs|μs|ms|s|m|h)", re.IGNORECASE)


class AgyHarness(Harness):
    """A model turn is reported before its tool steps, so a turn is held back
    and emitted as one `ai` event with its tool calls, followed by the `tool`
    events of the calls that ended, when the next turn, a `checkpoint` (agy's
    own compaction), the `result` or the end of the stream comes. A call that
    ends after its turn was emitted (a long command goes to the background)
    becomes a `tool` event at once.

    The totals are the sum of this run's steps, never `result.usage`: on a
    resumed conversation that counts the whole conversation, earlier tries
    too. There is no cost: it is a subscription. A helper agent's own tokens
    are not in the stream, so they are not in the totals either.
    """

    default_model = settings.harness.agy.default_model

    def __init__(self) -> None:
        self._session_id = ""
        self._total = Tokens()
        self._seen_usage_steps: set[int] = set()
        self._checkpoint_steps: set[int] = set()
        self._turn = Turn()
        self._turn_index: int | None = None  # the agent_response being collected, if any
        self._turn_usage: Tokens | None = None
        self._emitted_call_ids: set[str] = set()  # calls already reported on an emitted `ai`
        self._last_at = datetime.now(tz=UTC)

    def command(self, job: Job) -> list[str]:
        """`--no-server` because the shared server belongs to the owner's own
        sessions and does not have the job's environment (the job's submit
        command needs it). `--disable-slash-commands` so that a task starting
        with `/` is a task and not a command. The prompt goes last.

        `--dangerously-skip-permissions` and `--mode auto` turn agy's terminal
        sandbox off. In print mode the shell is sandboxed by default and its
        `run_command` has no `BypassSandbox` argument (that is the terminal
        UI's), so the sandbox cannot be lifted per command: it denies the
        exec of CLIs such as `ai` and `af` (`operation not permitted: ai`)
        and every write outside the workdir. A headless job has nobody to
        approve a bypass, so both switches are named here rather than the
        sandbox being off only as skip-permissions' side effect."""
        argv = [
            "agy",
            "--no-server",
            "--dangerously-skip-permissions",
            "--mode",
            "auto",
            "--output-format",
            "stream-json",
            "--model",
            job.model,
        ]
        if job.session_id:
            argv += ["--conversation", job.session_id]
        return [*argv, "--disable-slash-commands", "-p", job.prompt]

    def validate_job(self, job: Job) -> None:
        """agy has no allow-list flag, so a job asking for one fails
        unretryably before it starts."""
        if job.tools:
            raise UnsupportedJobTools(f"agy harness takes no tool allow-list, got: {job.tools}")

    def new_session_command(self, workdir: str) -> list[str]:
        """agy refuses an id we choose, but started with its input closed (what
        `start_process` does) it opens a conversation, prints one `init` line
        and exits after about 3 s without calling a model."""
        return [
            "agy",
            "--no-server",
            "--output-format",
            "stream-json",
            "--input-format",
            "stream-json",
        ]

    def parse_session(self, stdout: str) -> str:
        """The `conversation_id` of the `init` line `new_session_command` printed."""
        for text in stdout.splitlines():
            decoded = decoded_line(text, Line)
            if decoded is not None:
                line, _ = decoded
                if line.event == LineType.INIT and line.conversation_id:
                    return line.conversation_id
        clip = settings.job.error_clip_chars
        raise ValueError(f"no session in: {stdout.strip()[:clip]}") from None

    def compact_command(self, session_id: str, model: str) -> list[str]:
        """It must name the model: without `--model` agy uses the owner's
        default model from its settings, another company's model with its own
        quota."""
        return [
            "agy",
            "--no-server",
            "--dangerously-skip-permissions",
            "--mode",
            "auto",
            "--output-format",
            "stream-json",
            "--model",
            model,
            "--conversation",
            session_id,
            "-p",
            "/compact",
        ]

    def environment(self) -> dict[str, str]:
        """agy's own compaction threshold, at the job's `compact_at_tokens`."""
        return {AUTO_COMPACT_ENV: str(settings.job.compact_at_tokens)}

    def parse_line(self, text: str) -> list[Event]:
        if not text.strip():
            return []
        decoded = decoded_line(text, Line)
        if decoded is None:
            return [self._unknown(text, raw={})]  # not JSON, or not a line shape
        line, raw = decoded
        self._last_at = datetime.now(tz=UTC)  # lines carry no time
        match line.event:
            case LineType.INIT:
                events = self._parse_init(line, raw)
            case LineType.STEP_UPDATE:
                events = (
                    [self._unknown(text, raw)]
                    if line.step_update is None
                    else self._parse_step(line.step_update, raw, text)
                )
            case LineType.RESULT:
                events = (
                    [self._unknown(text, raw)]
                    if line.result is None
                    else self._parse_result(line.result, raw)
                )
            case _:
                events = [self._unknown(text, raw)]
        return events

    def end_of_stream(self) -> list[Event]:
        """The held turn, never `finished`: a run without `result` is a crash."""
        return self._flush_turn(raw={})

    def _parse_init(self, line: Line, raw: dict[str, Any]) -> list[Event]:
        if self._session_id or not line.conversation_id:
            return []  # a repeated init, or one naming nothing
        self._session_id = line.conversation_id
        return [self._event(EventKind.SESSION, raw)]

    def _parse_result(self, result: Result, raw: dict[str, Any]) -> list[Event]:
        self._remember_session(result.conversation_id)
        if result.status != "SUCCESS":
            raise _failure_for(result)
        events = self._flush_turn(raw)
        events.append(self._event(EventKind.FINISHED, raw, usage=self._total, cost_usd=0.0))
        return events

    def _parse_step(self, step: StepUpdate, raw: dict[str, Any], text: str) -> list[Event]:
        self._remember_session(step.conversation_id)
        if step.tool_name:
            return self._parse_tool(step, raw)
        match step.step_type:
            case StepType.AGENT_RESPONSE:
                return self._parse_agent_response(step, raw)
            case StepType.CHECKPOINT:
                return self._parse_checkpoint(step, raw)
            case StepType.USER_INPUT | StepType.SYSTEM_MESSAGE | StepType.ERROR_MESSAGE:
                return []
            case _:
                return [self._unknown(text, raw)]

    def _parse_agent_response(self, step: StepUpdate, raw: dict[str, Any]) -> list[Event]:
        """Collect one turn's text and usage. A new turn's first line emits the
        held turn before its own text is collected."""
        events: list[Event] = []
        if self._turn_index is None:
            self._turn_index = step.step_index
        elif step.step_index != self._turn_index:
            events = self._flush_turn(raw)
            self._turn_index = step.step_index
        if step.text_delta:
            self._turn.text.append(step.text_delta)
        if step.usage is not None and self._add_usage_once(step):
            self._turn_usage = _to_tokens(step.usage)
        return events

    def _parse_tool(self, step: StepUpdate, raw: dict[str, Any]) -> list[Event]:
        if step.state == StepState.ACTIVE:
            return self._collect_tool_call(step)
        if step.state in (StepState.DONE, StepState.ERROR):
            return self._parse_tool_end(step, raw)
        return []

    def _collect_tool_call(self, step: StepUpdate) -> list[Event]:
        """The call, on the held turn it follows. One whose turn already went
        out is remembered as emitted, so its ending becomes a `tool` at once."""
        call_id = str(step.step_index)
        if self._belongs_to_held_turn(step.step_index):
            if call_id not in {call.id for call in self._turn.calls}:
                self._turn.calls.append(_tool_call(step))
        else:
            self._emitted_call_ids.add(call_id)
        return []

    def _parse_tool_end(self, step: StepUpdate, raw: dict[str, Any]) -> list[Event]:
        """The ending of a call: buffered behind its turn's `ai` while the turn
        is held, emitted at once when the turn already went out."""
        event = self._tool_event(step, raw)
        call_id = str(step.step_index)
        if call_id in {call.id for call in self._turn.calls}:
            self._turn.tools.append(event)
            return []
        if call_id not in self._emitted_call_ids and self._belongs_to_held_turn(step.step_index):
            self._turn.calls.append(_tool_call(step))
            self._turn.tools.append(event)
            return []
        return [event]

    def _parse_checkpoint(self, step: StepUpdate, raw: dict[str, Any]) -> list[Event]:
        """agy compacted by itself. Its usage goes into the totals (the next
        turns read far less), but not on this event, or the context watch
        would kill the run for the size it just got rid of."""
        self._add_usage_once(step)
        if step.step_index in self._checkpoint_steps:
            return []
        self._checkpoint_steps.add(step.step_index)
        events = self._flush_turn(raw)
        events.append(self._event(EventKind.COMPACTION, raw, content="agy compacted its context"))
        return events

    def _flush_turn(self, raw: dict[str, Any]) -> list[Event]:
        """The held turn as `ai` with its calls, plus its ended calls' `tool`
        events; the calls are remembered as emitted. An empty turn (no text,
        no calls) emits nothing, but its usage stays in the totals."""
        turn, usage = self._turn, self._turn_usage
        self._turn = Turn()
        self._turn_usage = None
        self._turn_index = None
        if turn.is_empty:
            return []
        self._emitted_call_ids.update(call.id for call in turn.calls)
        ai = self._event(
            EventKind.AI,
            raw,
            content="".join(turn.text),
            tool_calls=turn.calls,
            usage=usage,
            cost_usd=0.0,
        )
        return [ai, *turn.tools]

    def _tool_event(self, step: StepUpdate, raw: dict[str, Any]) -> Event:
        """One ended call. A shell command that exits non-zero is DONE, not an
        error of the tool; only state ERROR fails the call."""
        failed = step.state == StepState.ERROR
        return self._event(
            EventKind.TOOL,
            raw,
            content=_tool_content(step, failed),
            tool_call_id=str(step.step_index),
            name=_tool_name(step),
            error=failed,
        )

    def _belongs_to_held_turn(self, step_index: int) -> bool:
        """A tool step follows the turn that made it, so its index is past
        that turn's."""
        return self._turn_index is not None and step_index > self._turn_index

    def _add_usage_once(self, step: StepUpdate) -> bool:
        """The step's usage into the totals, once per step index; True when it
        was counted now."""
        if step.usage is None or step.step_index in self._seen_usage_steps:
            return False
        self._seen_usage_steps.add(step.step_index)
        self._total = self._total + _to_tokens(step.usage)
        return True

    def _remember_session(self, conversation_id: str) -> None:
        """The session id a step names, when no `init` line named it first."""
        if not self._session_id and conversation_id:
            self._session_id = conversation_id

    def _unknown(self, text: str, raw: dict[str, Any]) -> Event:
        """A line this harness has no rule for; kept so a stream can be debugged."""
        return self._event(EventKind.UNKNOWN, raw, content=text.rstrip("\n"))

    def _event(self, kind: EventKind, raw: dict[str, Any], **fields: Any) -> Event:
        return Event(kind=kind, at=self._last_at, session_id=self._session_id, raw=raw, **fields)


def _tool_call(step: StepUpdate) -> ToolCall:
    return ToolCall(id=str(step.step_index), name=_tool_name(step), args=_args_of(step))


def _tool_name(step: StepUpdate) -> str:
    if step.tool_name:
        return step.tool_name
    return step.tool_info.name if step.tool_info is not None else ""


def _args_of(step: StepUpdate) -> dict[str, Any]:
    """A subagent's arguments are its `subagent_info`; a tool's, its parameters."""
    if step.subagent_info:
        return dict(step.subagent_info)
    return dict(step.tool_info.parameters) if step.tool_info is not None else {}


def _tool_content(step: StepUpdate, failed: bool) -> str:
    """A tool's output; on ERROR, the error's message instead."""
    if step.tool_info is not None:
        if failed:
            return _error_message(step.tool_info) or step.tool_info.output
        return step.tool_info.output
    output = step.subagent_info.get("output")
    return output if isinstance(output, str) else ""


def _error_message(tool_info: ToolInfo) -> str:
    if isinstance(tool_info.error, str):
        return tool_info.error
    return tool_info.error.message if tool_info.error is not None else ""


def _failure_for(result: Result) -> JobFailed:
    """The typed failure for a result that is not SUCCESS: a quota error that
    says when it lifts is `RateLimited`, a quota error naming no time is a
    provider error (as codex does), and so is any other error.

    No real quota error was available when this was written; the wording
    comes from other versions."""
    error = result.error
    reset = _rate_limit_reset(error)
    if reset is not None:
        return RateLimited(reset)
    clip = settings.job.error_clip_chars
    return ProviderError(f"agy ended with {result.status}: {error[:clip]}")


def _rate_limit_reset(error: str) -> datetime | None:
    """When a quota error lifts (`resets in|after <Go duration>`), now plus
    that duration; None when the error names no quota or no time."""
    if not any(word in error.lower() for word in _QUOTA_WORDS):
        return None
    match = _RESET_AFTER.search(error)
    if match is None:
        return None
    return datetime.now(UTC) + _go_duration(match.group(1))


def _go_duration(text: str) -> timedelta:
    """A Go duration (`2h15m30s`, `58.2s`) as a timedelta."""
    total = timedelta()
    for amount, unit in _DURATION_PART.findall(text):
        value = float(amount)
        match unit.lower():
            case "h":
                total += timedelta(hours=value)
            case "m":
                total += timedelta(minutes=value)
            case "s":
                total += timedelta(seconds=value)
            case "ms":
                total += timedelta(milliseconds=value)
            case "us" | "µs" | "μs":
                total += timedelta(microseconds=value)
            case "ns":
                total += timedelta(microseconds=value / 1000)
    return total


def _to_tokens(usage: StepUsage) -> Tokens:
    return Tokens(
        input=usage.input_tokens,
        output=usage.output_tokens,
        cache_read=usage.cache_read_tokens,
    )
