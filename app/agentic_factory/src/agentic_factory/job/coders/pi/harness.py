import sys
from datetime import UTC, datetime
from typing import Any

from agentic_factory.event import Event, EventKind, ToolCall
from agentic_factory.failure import ContextPressure, ProviderError
from agentic_factory.job.coders.decode import decoded_line
from agentic_factory.job.coders.harness import Harness
from agentic_factory.job.coders.pi.stream import (
    IGNORED_TYPES,
    Line,
    LineType,
    Message,
    Role,
    StopReason,
)
from agentic_factory.job.coders.pi.stream import (
    Usage as StepUsage,
)
from agentic_factory.job.contract import Job
from agentic_factory.settings.load import settings
from agentic_factory.tokens import Tokens

BRIDGE_MODULE = "agentic_factory.job.coders.pi.bridge"
SHELL_TOOL = "bash"  # pi's shell tool: the one that runs `af output submit`


class PiHarness(Harness):
    """One `message_end` is one event, nothing buffered: an assistant message
    is one `ai` event (its text blocks, its tool calls, its usage and cost),
    a toolResult message is one `tool` event, and `agent_settled` is
    `finished` with the totals summed over the run's turns (compaction
    summaries included). `agent_end` is not the end: pi may still retry or
    compact-and-retry after it, so only `agent_settled` finishes a run.

    The harness raises its own failures because pi retries a failed turn
    itself (three attempts) and still exits 0: an assistant message ending
    in `error` or `aborted` becomes a `ProviderError`, `length` a
    `ContextPressure`. The factory's retry then owns the backoff.

    Compaction: `/compact` as a `-p` prompt does not compact — pi sends it
    to the model as plain text (measured on 1.12.0) — so `compact_command`
    is the RPC bridge (`bridge.py`), a run of its own before a resume, as
    for claude and codex. Mid-run pi compacts by itself near the model's own
    limit, reported here as a `compaction` event.
    """

    default_model = settings.harness.pi.default_model

    def __init__(self) -> None:
        self._session_id = ""
        self._total = Tokens()
        self._cost = 0.0
        self._finished = False
        self._last_at = datetime.now(tz=UTC)

    def command(self, job: Job) -> list[str]:
        """`--session-id` creates the session with our id or resumes the one
        with it (the id is ours, as for claude, so no session is made ahead).
        The prompt goes last, after `--`, so one starting with `-` or `/` is a
        task and never an option or a slash command."""
        argv = ["pi", "-p", "--mode", "json", "--model", job.model]
        if job.session_id:
            argv += ["--session-id", job.session_id]
        if job.tools:
            argv += ["--tools", ",".join(job.tools)]
        return [*argv, "--", job.prompt]

    def tools_with_command(self, tools: list[str], command: str) -> list[str]:
        """`bash` added to a restricted list: pi's allow-list names tools, not
        commands, so it cannot allow only the submit command the way claude's
        `Bash(<command>:*)` does. An empty list already allows everything."""
        if not tools or SHELL_TOOL in tools:
            return tools
        return [*tools, SHELL_TOOL]

    def compact_command(self, session_id: str, model: str) -> list[str]:
        """The bridge compacts over pi's RPC mode; a `-p /compact` prompt
        would only be text sent to the model."""
        return [sys.executable, "-m", BRIDGE_MODULE, "compact", session_id, model]

    def parse_line(self, text: str) -> list[Event]:
        if not text.strip():
            return []
        decoded = decoded_line(text, Line)
        if decoded is None:
            return [self._unknown(text, raw={})]  # not JSON, or not a line shape
        line, raw = decoded
        match line.type:
            case LineType.SESSION:
                events = self._parse_session(line, raw)
            case LineType.MESSAGE_END:
                events = (
                    [self._unknown(text, raw)]
                    if line.message is None
                    else self._parse_message(line.message, raw)
                )
            case LineType.COMPACTION_END:
                events = self._parse_compaction_end(line, raw)
            case LineType.AGENT_SETTLED:
                events = self._parse_settled(line, raw)
            case t if t in IGNORED_TYPES:
                events = []
            case _:
                events = [self._unknown(text, raw)]
        return events

    def end_of_stream(self) -> list[Event]:
        """Nothing: a stream without `agent_settled` never earns `finished`."""
        return []

    def _parse_session(self, line: Line, raw: dict[str, Any]) -> list[Event]:
        if self._session_id or not line.id:
            return []  # a repeated header, or one naming nothing
        self._session_id = line.id
        self._last_at = _at_of(line.timestamp) or self._last_at
        return [self._event(EventKind.SESSION, raw)]

    def _parse_message(self, message: Message, raw: dict[str, Any]) -> list[Event]:
        self._last_at = message.at or self._last_at
        match message.role:
            case Role.ASSISTANT:
                return self._parse_assistant(message, raw)
            case Role.TOOL_RESULT:
                return [self._tool_event(message, raw)]
            case _:
                return []  # system, user, and roles pi may add: not counted

    def _parse_assistant(self, message: Message, raw: dict[str, Any]) -> list[Event]:
        match message.stop_reason:
            case StopReason.ERROR:
                raise ProviderError(f"pi ended with error: {_clip(message.error_message)}")
            case StopReason.ABORTED:
                text = _clip(message.error_message)
                raise ProviderError(f"pi run aborted: {text}" if text else "pi run aborted")
            case StopReason.LENGTH:
                raise ContextPressure(
                    f"pi stopped: {_clip(message.error_message) or 'length reached'}"
                )
            case StopReason.STOP | StopReason.TOOL_USE:
                pass
            case _:
                return []  # pending/deferred: not a terminal message yet

        usage = _to_tokens(message.usage) if message.usage is not None else None
        cost = message.usage.cost.total if message.usage is not None else 0.0
        self._add_to_totals(usage, cost)
        calls = [
            ToolCall(id=b.id, name=b.name, args=b.arguments)
            for b in message.blocks
            if b.type == "toolCall"
        ]
        return [
            self._event(
                EventKind.AI,
                raw,
                content=message.text,
                tool_calls=calls,
                usage=usage,
                cost_usd=cost,
            )
        ]

    def _tool_event(self, message: Message, raw: dict[str, Any]) -> Event:
        return self._event(
            EventKind.TOOL,
            raw,
            content=message.text,
            tool_call_id=message.tool_call_id,
            name=message.tool_name,
            error=message.is_error,
        )

    def _parse_compaction_end(self, line: Line, raw: dict[str, Any]) -> list[Event]:
        """pi compacted by itself. The summary call's usage goes into the
        totals (it was billed), but not on this event, as for agy's
        checkpoint: the context watch must not read the size being shed."""
        if line.aborted:
            return []
        if line.result is not None:
            self._add_to_totals(
                _to_tokens(line.result.usage) if line.result.usage is not None else None,
                line.result.usage.cost.total if line.result.usage is not None else 0.0,
            )
            return [
                self._event(
                    EventKind.COMPACTION,
                    raw,
                    content=(
                        f"pi compacted its context "
                        f"({line.result.tokens_before} -> ~{line.result.estimated_tokens_after})"
                    ),
                )
            ]
        if line.error_message:
            return [
                self._event(
                    EventKind.COMPACTION,
                    raw,
                    content=f"pi compaction failed: {_clip(line.error_message)}",
                )
            ]
        return []

    def _parse_settled(self, line: Line, raw: dict[str, Any]) -> list[Event]:
        if line.aborted:
            raise ProviderError("pi run aborted")
        if self._finished:
            return []
        self._finished = True
        return [self._event(EventKind.FINISHED, raw, usage=self._total, cost_usd=self._cost)]

    def _add_to_totals(self, usage: Tokens | None, cost: float) -> None:
        if usage is not None:
            self._total = self._total + usage
            self._cost += cost

    def _unknown(self, text: str, raw: dict[str, Any]) -> Event:
        """A line this harness has no rule for; kept so a stream can be debugged."""
        return self._event(EventKind.UNKNOWN, raw, content=text.rstrip("\n"))

    def _event(self, kind: EventKind, raw: dict[str, Any], **fields: Any) -> Event:
        return Event(kind=kind, at=self._last_at, session_id=self._session_id, raw=raw, **fields)


def _clip(text: str) -> str:
    return text[: settings.job.error_clip_chars]


def _at_of(timestamp: str | None) -> datetime | None:
    """The session header's ISO timestamp; None when it is not one."""
    if not timestamp:
        return None
    try:
        return datetime.fromisoformat(timestamp.replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        return None


def _to_tokens(usage: StepUsage) -> Tokens:
    return Tokens(
        input=usage.input,
        output=usage.output,
        cache_read=usage.cache_read,
        cache_write=usage.cache_write,
    )
