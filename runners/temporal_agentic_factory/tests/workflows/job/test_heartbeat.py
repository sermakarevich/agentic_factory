from datetime import UTC, datetime

from temporalio.testing import ActivityEnvironment

from agentic_factory.event import Event, EventKind, ToolCall
from agentic_factory.tokens import Tokens
from temporal_agentic_factory.workflows.job.heartbeat import Heartbeat, HeartbeatCallback, described


def test_last_reads_a_plain_dict_or_nothing() -> None:
    assert Heartbeat.last_of_previous_try([]) is None
    last = Heartbeat.last_of_previous_try([{"at": None, "events": 3, "context_tokens": 7}])
    assert last is not None and last.context_tokens == 7 and last.events == 3


async def test_callback_heartbeats_every_event_with_the_count() -> None:
    sent: list[Heartbeat] = []
    env = ActivityEnvironment()
    env.on_heartbeat = lambda *details: sent.append(details[0])
    callback = HeartbeatCallback()

    async def feed() -> None:
        now = datetime.now(UTC)
        await callback.on_event(Event(kind=EventKind.SESSION, at=now, session_id="s1"))
        await callback.on_event(Event(kind=EventKind.AI, at=now, content="x"))

    await env.run(feed)
    assert [h.events for h in sent] == [1, 2] and sent[-1].at is not None


async def test_a_line_without_an_event_is_a_heartbeat_that_keeps_the_state() -> None:
    sent: list[Heartbeat] = []
    env = ActivityEnvironment()
    env.on_heartbeat = lambda *details: sent.append(details[0])
    callback = HeartbeatCallback()

    async def feed() -> None:
        usage = Tokens(input=100)
        await callback.on_event(Event(kind=EventKind.AI, at=datetime.now(UTC), usage=usage))
        await callback.on_line()

    await env.run(feed)
    assert len(sent) == 2 and sent[1] == sent[0] and sent[1].context_tokens == 100


async def test_callback_keeps_the_context_size_of_the_last_turn() -> None:
    env = ActivityEnvironment()
    callback = HeartbeatCallback()
    now = datetime.now(UTC)

    async def feed() -> None:
        usage = Tokens(input=100, cache_read=50)
        await callback.on_event(Event(kind=EventKind.AI, at=now, usage=usage))
        await callback.on_event(Event(kind=EventKind.TOOL, at=now))

    await env.run(feed)
    assert callback.state.context_tokens == 150


def test_the_last_event_is_described_in_a_few_words() -> None:
    now = datetime.now(UTC)
    assert (
        described(Event(kind=EventKind.TOOL, at=now, name="Bash", error=True)) == "tool Bash failed"
    )
    calls = [ToolCall(id="1", name="Read"), ToolCall(id="2", name="Edit")]
    assert described(Event(kind=EventKind.AI, at=now, tool_calls=calls)) == "ai -> Read, Edit"
    assert (
        described(Event(kind=EventKind.AI, at=now, content="  The tests\n pass "))
        == "ai: The tests pass"
    )
    assert described(Event(kind=EventKind.SESSION, at=now)) == "session"


async def test_callback_carries_the_last_event() -> None:
    env = ActivityEnvironment()
    callback = HeartbeatCallback()

    async def feed() -> None:
        await callback.on_event(Event(kind=EventKind.TOOL, at=datetime.now(UTC), name="Read"))

    await env.run(feed)
    assert callback.state.last == "tool Read"
