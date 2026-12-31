import json
import sys
from typing import Any

import pytest

from agentic_factory.event import Event, EventKind
from agentic_factory.failure import ContextPressure, ProviderError
from agentic_factory.job.coders.pi.harness import PiHarness
from agentic_factory.job.contract import Job
from agentic_factory.job.ledger import Ledger
from agentic_factory.settings.load import settings
from agentic_factory.tokens import Tokens

# Line shapes as pi 1.12.0 `-p --mode json` prints them (smoke runs, Dec 31
# 2026): the thinking blocks and their signatures are left out here; the
# harness never reads them.
SESSION_ID = "1c72705f-d8f4-48c4-bea6-725accf8bb37"
CALL_ID = "call_01a2cb1e9f10739f8dcc830c096c76f9|fc_01a2cb1e9f10739f8dcc830c096c76f9"


def parse_all(harness: PiHarness, text: str) -> list[Event]:
    return [event for line in text.splitlines() for event in harness.parse_line(line)]


def usage(
    input_: int = 0, output: int = 0, cache_read: int = 0, cache_write: int = 0
) -> dict[str, Any]:
    total = input_ + output + cache_read + cache_write
    return {
        "input": input_,
        "output": output,
        "cacheRead": cache_read,
        "cacheWrite": cache_write,
        "totalTokens": total,
        "cost": {"input": 0.0, "output": 0.0, "cacheRead": 0.0, "cacheWrite": 0.0, "total": 0.001},
    }


def session_line() -> str:
    return json.dumps(
        {
            "type": "session",
            "version": 3,
            "id": SESSION_ID,
            "timestamp": "2026-12-31T08:01:50.497Z",
            "cwd": "/work",
        }
    )


def assistant_line(
    text: str,
    stop: str = "stop",
    turn_usage: dict[str, Any] | None = None,
    calls: list[dict[str, Any]] | None = None,
    error: str = "",
) -> str:
    content: list[dict[str, Any]] = [{"type": "thinking", "thinking": ""}]
    if text:
        content.append({"type": "text", "text": text})
    content.extend(calls or [])
    message: dict[str, Any] = {
        "role": "assistant",
        "content": content,
        "api": "openai-responses",
        "provider": "opencode-go",
        "model": "muse-ember-1.1",
        "usage": turn_usage if turn_usage is not None else usage(),
        "stopReason": stop,
        "timestamp": 1798704111700,
    }
    if error:
        message["errorMessage"] = error
    return json.dumps({"type": "message_end", "message": message})


def tool_call() -> dict[str, Any]:
    return {
        "type": "toolCall",
        "id": CALL_ID,
        "name": "bash",
        "arguments": {"command": "printf HELLO_PI2 > hello.txt"},
    }


def tool_result_line(text: str = "(no output)", is_error: bool = False) -> str:
    return json.dumps(
        {
            "type": "message_end",
            "message": {
                "role": "toolResult",
                "toolCallId": CALL_ID,
                "toolName": "bash",
                "content": [{"type": "text", "text": text}],
                "isError": is_error,
                "timestamp": 1798704111670,
            },
        }
    )


def settled(aborted: bool = False) -> str:
    return json.dumps({"type": "agent_settled", "aborted": aborted})


def tools_stream() -> str:
    """One bash call and the final answer, with the lifecycle and streaming
    lines pi prints around them (kept, as pi prints them, to prove they say
    nothing)."""
    lines = [
        session_line(),
        '{"type": "agent_start"}',
        '{"type": "turn_start"}',
        json.dumps({"type": "message_start", "message": {"role": "system", "content": ""}}),
        json.dumps({"type": "message_end", "message": {"role": "system", "content": ""}}),
        '{"type": "message_start", "message": {"role": "user", "content": []}}',
        json.dumps(
            {
                "type": "message_end",
                "message": {
                    "role": "user",
                    "content": [{"type": "text", "text": "run it"}],
                    "timestamp": 1798704110543,
                },
            }
        ),
        assistant_line("Running your command now.", "toolUse", usage(1735, 92), [tool_call()]),
        json.dumps(
            {
                "type": "tool_execution_start",
                "toolCallId": CALL_ID,
                "toolName": "bash",
                "args": {"command": "printf HELLO_PI2 > hello.txt"},
            }
        ),
        json.dumps(
            {
                "type": "tool_execution_end",
                "toolCallId": CALL_ID,
                "toolName": "bash",
                "result": {"content": [{"type": "text", "text": "(no output)"}]},
                "isError": False,
            }
        ),
        tool_result_line(),
        '{"type": "turn_end", "toolResults": []}',
        assistant_line("DONE_TOOLS", "stop", usage(197, 17, cache_read=1652)),
        '{"type": "agent_end", "messages": [], "willRetry": false}',
        settled(),
    ]
    return "\n".join(lines)


def test_command_names_model_and_session_and_puts_the_prompt_last() -> None:
    job = Job(provider="pi", model="opencode-go/muse-ember-1.1", prompt="/do it", workdir="/tmp")
    harness = PiHarness()
    assert harness.command(job) == [
        "pi",
        "-p",
        "--mode",
        "json",
        "--model",
        "opencode-go/muse-ember-1.1",
        "--",
        "/do it",
    ]
    resumed = job.model_copy(update={"prompt": "hi", "session_id": "s1", "tools": ["read", "bash"]})
    argv = harness.command(resumed)
    assert argv[argv.index("--session-id") + 1] == "s1"
    assert argv[argv.index("--tools") + 1] == "read,bash"
    assert argv[-2:] == ["--", "hi"]


def test_default_model_comes_from_settings() -> None:
    assert (
        PiHarness.default_model == settings.harness.pi.default_model == "opencode-go/muse-ember-1.1"
    )


def test_the_session_id_is_ours() -> None:
    assert PiHarness().new_session_command("/work") == []


def test_tools_with_command_adds_bash_to_a_restricted_list() -> None:
    harness = PiHarness()
    assert harness.tools_with_command([], "af output submit") == []
    assert harness.tools_with_command(["read"], "af output submit") == ["read", "bash"]
    assert harness.tools_with_command(["read", "bash"], "af output submit") == ["read", "bash"]


def test_compact_command_is_the_rpc_bridge() -> None:
    assert PiHarness().compact_command("s1", "opencode-go/muse-ember-1.1") == [
        sys.executable,
        "-m",
        "agentic_factory.job.coders.pi.bridge",
        "compact",
        "s1",
        "opencode-go/muse-ember-1.1",
    ]


def test_tools_stream_becomes_events() -> None:
    harness = PiHarness()
    events = parse_all(harness, tools_stream())
    assert [e.kind for e in events] == [
        EventKind.SESSION,
        EventKind.AI,
        EventKind.TOOL,
        EventKind.AI,
        EventKind.FINISHED,
    ]
    session, turn1, tool, turn2, finished = events
    assert session.session_id == SESSION_ID
    assert all(e.session_id == SESSION_ID for e in events)
    assert turn1.content == "Running your command now."
    assert turn1.tool_calls[0].id == CALL_ID
    assert turn1.tool_calls[0].name == "bash"
    assert turn1.tool_calls[0].args == {"command": "printf HELLO_PI2 > hello.txt"}
    assert turn1.usage == Tokens(input=1735, output=92)
    assert tool.tool_call_id == CALL_ID and tool.name == "bash" and tool.content == "(no output)"
    assert not tool.error
    assert turn2.content == "DONE_TOOLS"
    assert turn2.usage == Tokens(input=197, output=17, cache_read=1652)
    assert finished.usage == Tokens(input=1932, output=109, cache_read=1652)
    assert finished.cost_usd == pytest.approx(0.002)
    ledger = Ledger()
    for event in events:
        ledger.add(event)
    assert ledger.tokens == finished.usage
    assert ledger.usage_known


def test_a_failed_tool_call_is_a_tool_event_with_error() -> None:
    lines = "\n".join(
        [
            session_line(),
            assistant_line("", "toolUse", usage(10, 5), [tool_call()]),
            tool_result_line("exit 1: nope", is_error=True),
            assistant_line("it failed", "stop", usage(10, 5)),
            settled(),
        ]
    )
    events = parse_all(PiHarness(), lines)
    tool = next(e for e in events if e.kind == EventKind.TOOL)
    assert tool.error and tool.content == "exit 1: nope"


def test_an_error_turn_raises_a_provider_error() -> None:
    line = assistant_line("", "error", usage(), error='400: {"message":"Model nope-9-xyz ..."}')
    with pytest.raises(ProviderError, match=r"pi ended with error: 400:.*nope-9-xyz"):
        PiHarness().parse_line(line)


def test_a_length_turn_raises_context_pressure() -> None:
    line = assistant_line("cut off", "length", usage(10, 5))
    with pytest.raises(ContextPressure, match="pi stopped:"):
        PiHarness().parse_line(line)


def test_an_aborted_turn_and_an_aborted_settle_raise_provider_errors() -> None:
    with pytest.raises(ProviderError, match="pi run aborted"):
        PiHarness().parse_line(assistant_line("", "aborted", usage()))
    with pytest.raises(ProviderError, match="pi run aborted"):
        PiHarness().parse_line(settled(aborted=True))


def test_a_pending_turn_says_nothing() -> None:
    assert PiHarness().parse_line(assistant_line("", "pending", usage())) == []


def test_auto_compaction_becomes_an_event_and_its_usage_counts_in_the_totals() -> None:
    lines = "\n".join(
        [
            session_line(),
            assistant_line("first", "stop", usage(100, 10)),
            json.dumps(
                {
                    "type": "compaction_end",
                    "reason": "threshold",
                    "result": {
                        "summary": "...",
                        "tokensBefore": 150000,
                        "estimatedTokensAfter": 32000,
                        "usage": usage(30000, 1000),
                    },
                    "aborted": False,
                    "willRetry": False,
                }
            ),
            assistant_line("second", "stop", usage(100, 10)),
            settled(),
        ]
    )
    events = parse_all(PiHarness(), lines)
    assert [e.kind for e in events] == [
        EventKind.SESSION,
        EventKind.AI,
        EventKind.COMPACTION,
        EventKind.AI,
        EventKind.FINISHED,
    ]
    compaction = events[2]
    assert compaction.content == "pi compacted its context (150000 -> ~32000)"
    assert compaction.usage is None  # the context watch must not read the shed size
    assert events[-1].usage == Tokens(input=30200, output=1020)


def test_a_failed_compaction_becomes_an_event_and_the_run_goes_on() -> None:
    line = json.dumps(
        {
            "type": "compaction_end",
            "reason": "manual",
            "aborted": False,
            "errorMessage": "Compaction failed: provider unavailable",
        }
    )
    (event,) = PiHarness().parse_line(line)
    assert event.kind == EventKind.COMPACTION
    assert event.content == "pi compaction failed: Compaction failed: provider unavailable"


def test_settled_finishes_once_and_a_stream_without_it_never_finishes() -> None:
    harness = PiHarness()
    parse_all(harness, session_line() + "\n" + assistant_line("hi", "stop", usage(1, 1)))
    assert harness.end_of_stream() == []  # no agent_settled: no finished invented
    (finished,) = harness.parse_line(settled())
    assert finished.kind == EventKind.FINISHED
    assert harness.parse_line(settled()) == []


def test_lines_without_a_rule_become_unknown_events_with_the_text() -> None:
    harness = PiHarness()
    assert harness.parse_line("") == [] and harness.parse_line("\n") == []
    (noise,) = harness.parse_line("plugin loaded: foo\n")
    assert noise.kind == EventKind.UNKNOWN and noise.content == "plugin loaded: foo"
    (novel,) = harness.parse_line('{"type": "something_new", "foo": 1}')
    assert novel.kind == EventKind.UNKNOWN and novel.raw["type"] == "something_new"
    (shapeless,) = harness.parse_line('{"foo": 1}')
    assert shapeless.kind == EventKind.UNKNOWN and shapeless.content == '{"foo": 1}'
