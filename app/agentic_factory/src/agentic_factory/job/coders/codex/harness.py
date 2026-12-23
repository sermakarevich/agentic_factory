"""The Codex coder: one bridge process per run over the App Server protocol.

The bridge (`agentic_factory.job.coders.codex.bridge`) owns the app-server
connection and prints its server-to-client JSON-RPC notifications unchanged,
one per stdout line. Each `thread/tokenUsage/updated` closes one model
request and becomes one `ai` event with that request's usage; each
`item/completed` tool outcome becomes one `tool` event at once, and its call
is reported on the next `ai` event, so no call is reported twice. Each
`turn/completed` with status `completed` becomes `finished` with the totals
summed over this run's requests; anything else terminal raises the typed
failure the notification carries. The stream never invents success: a stream
that ends without `turn/completed` ends without `finished`.
"""

import json
import sys
from datetime import UTC, datetime
from typing import Any

from agentic_factory.event import Event, EventKind, ToolCall
from agentic_factory.failure import (
    CoderNotFound,
    ContextPressure,
    JobFailed,
    ProviderError,
    RateLimited,
    SessionNotCreated,
    UnsupportedJobTools,
)
from agentic_factory.job.coders.codex import stream as wire
from agentic_factory.job.coders.codex.stream import ThreadTokenUsage
from agentic_factory.job.coders.harness import Harness
from agentic_factory.job.contract import Job
from agentic_factory.settings.load import settings
from agentic_factory.tokens import Tokens

BRIDGE_MODULE = "agentic_factory.job.coders.codex.bridge"


class CodexHarness(Harness):
    default_model = settings.harness.codex.default_model
    submission_tool = "factory.submit"
    # `compact_command` is a run of its own, before a resume; nothing is queued
    # beside a live session, so the context watch does not compact mid-run.

    def __init__(self) -> None:
        self._session_id = ""
        self._total = Tokens()
        self._seen_total: tuple[int, ...] | None = None
        self._text: list[str] = []
        self._calls: list[ToolCall] = []
        self._rate_limit_reset: datetime | None = None
        self._last_at = datetime.now(tz=UTC)

    def command(self, job: Job) -> list[str]:
        """One bridge `run`: `--submit` when the job wants the factory submit
        tool exposed, then the thread, model and prompt after `--` so the
        prompt is never parsed as a flag."""
        argv = [sys.executable, "-m", BRIDGE_MODULE, "run"]
        if job.submit_with_tool:
            argv.append("--submit")
        return [*argv, "--", job.session_id, job.model, job.prompt]

    def validate_job(self, job: Job) -> None:
        """Codex runs under its own sandbox and approval policy, so a tool
        allow-list cannot be enforced: a job asking for one fails unretryably
        before it starts."""
        if job.tools:
            raise UnsupportedJobTools(f"codex harness takes no tool allow-list, got: {job.tools}")

    def new_session_command(self, workdir: str) -> list[str]:
        """Ask the bridge for a thread. It runs in the workdir, like every
        session call, so no directory argument is needed."""
        return [sys.executable, "-m", BRIDGE_MODULE, "create"]

    def parse_session(self, stdout: str) -> str:
        """The thread id `create` printed: JSON carrying it, or the bare id."""
        found = _thread_id_in(stdout.strip())
        if found:
            return found
        clip = settings.job.error_clip_chars
        raise ValueError(f"no session in: {stdout.strip()[:clip]}") from None

    def compact_command(self, session_id: str, model: str) -> list[str]:
        """Compact the thread in a run of its own, before a resume."""
        return [sys.executable, "-m", BRIDGE_MODULE, "compact", session_id]

    def parse_line(self, text: str) -> list[Event]:
        if not text.strip():
            return []
        message = _decoded(text)
        if message is None:
            return [self._unknown(text, raw={})]
        return self._parse_message(text, message)

    def _parse_message(self, text: str, message: dict[str, Any]) -> list[Event]:
        method = message.get("method")
        params = message.get("params")
        if not isinstance(method, str) or not isinstance(params, dict):
            return [self._unknown(text, raw=message)]
        self._last_at = wire.event_at(method, params) or datetime.now(UTC)
        thread_id = wire.thread_id_of(method, params)
        if thread_id and thread_id != self._session_id:
            if self._session_id:
                return [self._unknown(text, raw=message)]  # do not mix threads
            self._session_id = thread_id
        return self._dispatch(text, method, params, message)

    def _dispatch(
        self, text: str, method: str, params: dict[str, Any], raw: dict[str, Any]
    ) -> list[Event]:
        match method:
            case wire.THREAD_STARTED | wire.THREAD_RESUMED:
                events = [self._session_event(raw)]
            case wire.ITEM_COMPLETED:
                events = self._parse_item_completed(text, params, raw)
            case wire.TOKEN_USAGE_UPDATED:
                events = self._parse_token_usage(params, raw)
            case wire.TURN_COMPLETED:
                events = self._parse_turn_completed(text, params, raw)
            case wire.ERROR:
                self._raise_notified_error(params)
                events = []  # temporary: willRetry said a retry carries on
            case wire.FACTORY_ERROR:
                raise _factory_error(params)
            case wire.RATE_LIMITS_UPDATED:
                if (reset := wire.reset_at_of(params)) is not None:
                    self._rate_limit_reset = reset
                events = []
            case _ if method in wire.IGNORED_METHODS:
                events = []
            case _:
                events = [self._unknown(text, raw=raw)]
        return events

    def end_of_stream(self) -> list[Event]:
        """Nothing: a stream without `turn/completed` never earns `finished`."""
        return []

    def _parse_item_completed(
        self, text: str, params: dict[str, Any], raw: dict[str, Any]
    ) -> list[Event]:
        item = params.get("item")
        if not isinstance(item, dict):
            return [self._unknown(text, raw=raw)]
        if (text_piece := wire.agent_text(item)) is not None:
            if text_piece:
                self._text.append(text_piece)
            return []
        call = wire.tool_call_of(item)
        if call is None:
            return []  # reasoning, plans, echoes: nothing to report
        outcome = wire.tool_outcome(item)
        content, failed = outcome if outcome is not None else ("", False)
        self._calls.append(call)
        return [
            Event(
                kind=EventKind.TOOL,
                at=self._last_at,
                session_id=self._session_id,
                content=content,
                tool_call_id=call.id,
                name=call.name,
                error=failed,
                raw=raw,
            )
        ]

    def _parse_token_usage(self, params: dict[str, Any], raw: dict[str, Any]) -> list[Event]:
        token_usage = params.get("tokenUsage")
        if not isinstance(token_usage, dict):
            return [self._unknown(_dump(params), raw=raw)]
        try:
            usage = ThreadTokenUsage.model_validate(token_usage)
        except ValueError:
            return [self._unknown(_dump(params), raw=raw)]
        key = wire.usage_key(usage.total)
        if key == self._seen_total:
            return []  # the same cumulative totals, delivered twice
        self._seen_total = key
        request = wire.to_tokens(usage.last)
        self._total = self._total + request
        content = "".join(self._text)
        self._text = []
        calls = self._calls
        self._calls = []
        return [
            Event(
                kind=EventKind.AI,
                at=self._last_at,
                session_id=self._session_id,
                content=content,
                tool_calls=calls,
                usage=request,
                cost_usd=0.0,
                raw=raw,
            )
        ]

    def _parse_turn_completed(
        self, text: str, params: dict[str, Any], raw: dict[str, Any]
    ) -> list[Event]:
        turn = params.get("turn")
        if not isinstance(turn, dict):
            return [self._unknown(text, raw=raw)]
        status = turn.get("status")
        if status == "completed":
            events = [self._flush_ai(raw)] if (self._text or self._calls) else []
            events.append(
                Event(
                    kind=EventKind.FINISHED,
                    at=self._last_at,
                    session_id=self._session_id,
                    usage=self._total if self._seen_total is not None else None,
                    cost_usd=0.0,  # the server reports no cost
                    raw=raw,
                )
            )
            return events
        if status in ("failed", "interrupted"):
            raise self._failure_for(_error_of(turn), f"turn {status}")
        return [self._unknown(text, raw=raw)]

    def _raise_notified_error(self, params: dict[str, Any]) -> None:
        """An `error` notification: temporary when a retry follows, else the
        typed failure it carries."""
        if params.get("willRetry", False):
            return
        error = params.get("error")
        raise self._failure_for(error if isinstance(error, dict) else {}, "codex reported an error")

    def _failure_for(self, error: dict[str, Any], default: str) -> JobFailed:
        """The typed failure for a Codex error: context exhaustion, an
        authorization or usage-limit failure (rate-limited only with a known
        reset), else the provider's message as-is."""
        message = error.get("message")
        text = message if isinstance(message, str) and message else default
        text = text[: settings.job.error_clip_chars]
        match wire.error_info_of(error):
            case "contextWindowExceeded":
                return ContextPressure(text)
            case "unauthorized":
                return ProviderError(text)
            case "usageLimitExceeded" if self._rate_limit_reset is not None:
                return RateLimited(self._rate_limit_reset)
            case _:
                return ProviderError(text)

    def _flush_ai(self, raw: dict[str, Any]) -> Event:
        """The buffered text and delivered calls as one `ai` event, carrying
        no usage: the requests it follows already reported theirs, so the
        totals stay consistent."""
        content = "".join(self._text)
        self._text = []
        calls = self._calls
        self._calls = []
        return Event(
            kind=EventKind.AI,
            at=self._last_at,
            session_id=self._session_id,
            content=content,
            tool_calls=calls,
            usage=None,
            cost_usd=0.0,
            raw=raw,
        )

    def _session_event(self, raw: dict[str, Any]) -> Event:
        return Event(kind=EventKind.SESSION, at=self._last_at, session_id=self._session_id, raw=raw)

    def _unknown(self, text: str, raw: dict[str, Any]) -> Event:
        """A line this harness has no rule for; kept so a stream can be debugged."""
        return Event(
            kind=EventKind.UNKNOWN,
            at=self._last_at,
            session_id=self._session_id,
            content=text.rstrip("\n"),
            raw=raw,
        )


def _decoded(text: str) -> dict[str, Any] | None:
    """The line as a JSON object; None when it is not JSON or not an object
    (a JSON-RPC response, for example, carries no method to dispatch on)."""
    try:
        message = json.loads(text)
    except ValueError:
        return None
    return message if isinstance(message, dict) else None


def _thread_id_in(text: str) -> str:
    """A thread id in `create` output: JSON carrying it, or the bare id."""
    if not text:
        return ""
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, dict):
        thread = data.get("thread")
        if isinstance(thread, dict) and _is_id(thread.get("id")):
            return str(thread["id"])
        for key in ("threadId", "thread_id", "id", "sessionId", "session_id"):
            if _is_id(data.get(key)):
                return str(data[key])
        return ""
    if isinstance(data, str):
        return data.strip() if _is_id(data.strip()) else ""
    return text if _is_id(text) else ""


def _is_id(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip()) and len(value.split()) == 1


def _error_of(turn: dict[str, Any]) -> dict[str, Any]:
    error = turn.get("error")
    return error if isinstance(error, dict) else {}


def _factory_error(params: dict[str, Any]) -> JobFailed:
    """The typed failure for a bridge `factory/error`: the coder is missing or
    the session is gone, else the bridge's message as a provider error."""
    kind = params.get("kind")
    message = params.get("message")
    text = message if isinstance(message, str) and message else f"codex bridge failed: {kind}"
    text = text[: settings.job.error_clip_chars]
    if kind == "coder_not_found":
        return CoderNotFound(text)
    if kind == "session_not_found":
        return SessionNotCreated(text)
    return ProviderError(text)


def _dump(params: dict[str, Any]) -> str:
    return json.dumps(params, sort_keys=True, default=str)
