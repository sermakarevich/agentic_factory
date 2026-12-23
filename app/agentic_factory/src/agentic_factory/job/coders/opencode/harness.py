from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError

from agentic_factory.event import Event, EventKind, ToolCall
from agentic_factory.failure import ContextPressure, ProviderError
from agentic_factory.job.coders.decode import decoded_line
from agentic_factory.job.coders.harness import Harness
from agentic_factory.job.coders.opencode.stream import (
    Created,
    Line,
    LineType,
    Message,
    MessageList,
    Reason,
    StepTokens,
    ToolStatus,
)
from agentic_factory.job.coders.turn import Turn
from agentic_factory.job.contract import Job
from agentic_factory.settings.load import settings
from agentic_factory.tokens import Tokens, Usage


class OpencodeHarness(Harness):
    """A turn is buffered and emitted as one `ai` event, followed by one `tool`
    event per tool call, when its `step_finish` arrives. Reason `stop` also
    emits `finished` with tokens and cost summed over turns.

    opencode sometimes exits before writing the last `step_finish` (seen on
    v2.0.12 with `--standalone`), so `end_of_stream()` takes a trailing turn
    of text alone for the final answer and emits `finished` without totals:
    the lost line carried the last turn's tokens, so the totals are not
    known. A stream that stops anywhere else is left unfinished.
    """

    default_model = settings.harness.opencode.default_model
    compacts_while_running = True  # the request is queued; the run applies it at its next step

    def __init__(self) -> None:
        self._session_id = ""
        self._total = Tokens()
        self._cost = 0.0
        self._turn = Turn()
        self._finished = False
        self._last_at = datetime.now(tz=UTC)

    def command(self, job: Job) -> list[str]:
        """`--standalone` is required: through the background service the final
        `step_finish` line is dropped (seen on v2.0.12), so the run never looks
        finished. `job.tools` is not enforced: opencode has no allow-list flag,
        `--auto` approves whatever its config permits."""
        argv = ["opencode", "run", "--standalone", "--auto", "--format", "json"]
        argv += ["--model", job.model]
        if job.session_id:
            argv += ["--session", job.session_id]
        return [*argv, job.prompt]

    def new_session_command(self, workdir: str) -> list[str]:
        """opencode names its sessions itself, so one is created through its API
        before the first try. Must run in the workdir: sessions are scoped by
        project. Errors come back as JSON on stdout with exit code 0."""
        return ["opencode", "api", "--standalone", "session.create", "-d", "{}"]

    def parse_session(self, stdout: str) -> str:
        try:
            return Created.model_validate_json(stdout).data.id
        except ValidationError:
            clip = settings.job.error_clip_chars
            raise ValueError(f"no session in: {stdout.strip()[:clip]}") from None

    def compact_command(self, session_id: str, model: str) -> list[str]:
        """Queues a compaction on the session's server; must run in the workdir,
        since opencode scopes sessions by project. Nothing is visible in the
        run's stream; the context shrinks at the next step."""
        argv = ["opencode", "api", "--standalone", "session.compact"]
        return [*argv, "--param", f"sessionID={session_id}", "-d", "{}"]

    def usage_command(self, session_id: str) -> list[str]:
        """The session's messages with their tokens and cost, from opencode's
        own store: the source of the totals its stream drops at exit (see
        `end_of_stream`). Must run in the workdir, like every session call."""
        argv = ["opencode", "api", "--standalone", "session.message.list"]
        return [*argv, "--param", f"sessionID={session_id}"]

    def parse_usage(self, stdout: str, since: datetime) -> Usage:
        """The assistant messages created at or after `since`, summed."""
        try:
            messages = MessageList.model_validate_json(stdout).data
        except ValidationError:
            clip = settings.job.error_clip_chars
            raise ValueError(f"no messages in: {stdout.strip()[:clip]}") from None
        turns = [m for m in messages if m.type == "assistant" and _at_or_after(m, since)]
        return sum((_usage_of(m) for m in turns), Usage())

    def parse_line(self, text: str) -> list[Event]:
        if not text.strip():
            return []
        decoded = decoded_line(text, Line)
        if decoded is None:
            return [self._unknown_step(text, raw={})]  # not JSON, or not a line shape
        line, raw = decoded
        self._last_at = line.at
        match line.type:
            case LineType.STEP_START:
                return self._parse_step_start(line, raw)
            case LineType.TEXT:
                self._collect_text(line)
            case LineType.TOOL_USE:
                self._collect_tool_call(line, raw)
            case LineType.STEP_FINISH:
                return self._parse_step_finish(line, raw)
            case LineType.ERROR:
                raise ProviderError(str(line.error)[: settings.job.error_clip_chars])
            case _:
                return [self._unknown_step(text, raw)]
        return []

    def end_of_stream(self) -> list[Event]:
        """What the stream still holds when it closes. A turn of text alone is
        the final answer whose `step_finish` opencode dropped: it is emitted
        with `finished` carrying no usage, since the dropped line held the
        last turn's tokens (the engine keeps the turns summed). Anything else (no session, a
        turn with tool calls, nothing buffered after a tool-calls step) means
        the coder stopped mid-work, so no `finished`: the engine reports a crash."""
        if self._finished or not self._session_id:
            return []
        if not self._turn.is_final_answer:
            return self._flush_turn(self._last_at, usage=None, cost=0.0, raw={})
        events = self._flush_turn(self._last_at, usage=None, cost=0.0, raw={})
        self._finished = True
        events.append(self._finished_event(self._last_at, usage=None, cost=0.0, raw={}))
        return events

    def _parse_step_start(self, line: Line, raw: dict[str, Any]) -> list[Event]:
        if self._session_id:
            return []
        self._session_id = line.session_id
        return [Event(kind=EventKind.SESSION, at=line.at, session_id=self._session_id, raw=raw)]

    def _collect_text(self, line: Line) -> None:
        self._turn.text.append(line.part.text)

    def _collect_tool_call(self, line: Line, raw: dict[str, Any]) -> None:
        """The call and its `tool` event, once the line carries the outcome."""
        part, state = line.part, line.part.state
        if state.status not in (ToolStatus.COMPLETED, ToolStatus.ERROR):
            return  # a later line for the same call carries the outcome
        self._turn.calls.append(ToolCall(id=part.id, name=part.tool, args=state.input))
        self._turn.tools.append(self._tool_event(line, raw))

    def _tool_event(self, line: Line, raw: dict[str, Any]) -> Event:
        part, state = line.part, line.part.state
        output = state.output if state.status == ToolStatus.COMPLETED else str(state.error or "")
        return Event(
            kind=EventKind.TOOL,
            at=line.at,
            session_id=self._session_id,
            content=output,
            tool_call_id=part.id,
            name=part.tool,
            error=state.status == ToolStatus.ERROR,
            raw=raw,
        )

    def _parse_step_finish(self, line: Line, raw: dict[str, Any]) -> list[Event]:
        part = line.part
        usage = _to_tokens(part.tokens)
        self._add_to_totals(usage, part.cost)
        _raise_if_length_reached(part.reason)
        events = self._flush_turn(line.at, usage, part.cost, raw)
        if part.reason == Reason.STOP:
            self._finished = True
            events.append(self._finished_event(line.at, self._total, self._cost, raw))
        return events

    def _add_to_totals(self, usage: Tokens, cost: float) -> None:
        self._total = self._total + usage
        self._cost += cost

    def _flush_turn(
        self, at: datetime, usage: Tokens | None, cost: float, raw: dict[str, Any]
    ) -> list[Event]:
        """Emit the collected turn as `ai`, with its tokens and cost, plus its
        `tool` events; start a new one."""
        if self._turn.is_empty:
            return []
        turn = Event(
            kind=EventKind.AI,
            at=at,
            session_id=self._session_id,
            content="".join(self._turn.text),
            tool_calls=self._turn.calls,
            usage=usage,
            cost_usd=cost,
            raw=raw,
        )
        events = [turn, *self._turn.tools]
        self._turn = Turn()
        return events

    def _unknown_step(self, text: str, raw: dict[str, Any]) -> Event:
        """A line this harness has no rule for; kept so a stream can be debugged."""
        return Event(
            kind=EventKind.UNKNOWN,
            at=self._last_at,
            session_id=self._session_id,
            content=text.rstrip("\n"),
            raw=raw,
        )

    def _finished_event(
        self, at: datetime, usage: Tokens | None, cost: float, raw: dict[str, Any]
    ) -> Event:
        """The `finished` event with the totals summed over the turns, or
        none when the coder never reported the last turn."""
        return Event(
            kind=EventKind.FINISHED,
            at=at,
            session_id=self._session_id,
            usage=usage,
            cost_usd=cost,
            raw=raw,
        )


def _raise_if_length_reached(reason: str) -> None:
    if reason == Reason.LENGTH:
        raise ContextPressure("opencode stopped: output or context length reached")


def _at_or_after(message: Message, since: datetime) -> bool:
    return message.time.created >= int(since.timestamp() * 1000)


def _usage_of(message: Message) -> Usage:
    tokens = _to_tokens(message.tokens) if message.tokens is not None else Tokens()
    return Usage(tokens=tokens, cost_usd=message.cost)


def _to_tokens(step: StepTokens) -> Tokens:
    return Tokens(
        input=step.input,
        output=step.output,
        cache_read=step.cache.read,
        cache_write=step.cache.write,
    )
