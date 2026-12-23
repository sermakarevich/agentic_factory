from collections.abc import Sequence
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field
from temporalio import activity

from agentic_factory.event import Event, EventKind
from agentic_factory.job.callback import JobCallback
from agentic_factory.job.context import context_of


class Heartbeat(BaseModel):
    """What one try tells the server as it runs: that it is alive, and how big
    the session's context is. The next try reads the last one back from
    `activity.info().heartbeat_details`. The session itself is in the job."""

    at: datetime | None = None
    events: int = 0
    context_tokens: int = Field(default=0, description="Context size of the last model turn.")
    last: str = Field(
        default="",
        description="The last event in a few words (`tool Bash`, `ai: Reading the tests...`): "
        "what the try is doing now, on its pending-activity card in the UI.",
    )

    @classmethod
    def last_of_previous_try(cls, details: Sequence[Any]) -> "Heartbeat | None":
        """The previous try's last heartbeat, or None on a first try. Details
        come back without a type hint, so as a plain dict."""
        if not details:
            return None
        first = details[0]
        return first if isinstance(first, cls) else cls.model_validate(first)


class HeartbeatCallback(JobCallback):
    """Heartbeats Temporal on every event, and on every line without one: the
    engine calls a coder stalled only when it writes nothing, and Temporal must
    not give up on it sooner. The SDK throttles the actual sends."""

    def __init__(self) -> None:
        self.state = Heartbeat()

    async def on_event(self, event: Event) -> None:
        self.state = Heartbeat(
            at=event.at,
            events=self.state.events + 1,
            context_tokens=_context_tokens_after(self.state, event),
            last=described(event),
        )
        activity.heartbeat(self.state)

    async def on_line(self) -> None:
        activity.heartbeat(self.state)


LAST_CHARS = 80


def described(event: Event) -> str:
    """The event in one short line: a tool by its name (`tool Read`, `tool Bash
    failed`), a model turn by its tools or the start of its text, the rest by
    its kind."""
    if event.kind == EventKind.TOOL:
        return f"tool {event.name}" + (" failed" if event.error else "")
    if event.kind == EventKind.AI and event.tool_calls:
        return "ai -> " + ", ".join(call.name for call in event.tool_calls)
    text = " ".join(event.content.split())
    return f"{event.kind.value}: {text[:LAST_CHARS]}" if text else event.kind.value


def _context_tokens_after(state: Heartbeat, event: Event) -> int:
    """The context of the last model turn: this event's when it is one and
    says so, else what the state had."""
    if event.kind == EventKind.AI:
        return context_of(event) or state.context_tokens
    return state.context_tokens
