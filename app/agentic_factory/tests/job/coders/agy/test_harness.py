import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from agentic_factory.event import Event, EventKind
from agentic_factory.failure import ProviderError, RateLimited, UnsupportedJobTools
from agentic_factory.job.coders.agy.harness import AgyHarness
from agentic_factory.job.contract import Job
from agentic_factory.job.ledger import Ledger
from agentic_factory.settings.load import settings
from agentic_factory.tokens import Tokens

FIXTURES = Path(__file__).parent / "fixtures"
TOOLS = FIXTURES / "tools.jsonl"
FAILED_TOOL = FIXTURES / "failed_tool.jsonl"
SUBAGENT = FIXTURES / "subagent.jsonl"
LONG_COMMAND = FIXTURES / "long_command.jsonl"
COMPACTED = FIXTURES / "compacted.jsonl"
RESUMED = FIXTURES / "resumed.jsonl"
BAD_MODEL = FIXTURES / "bad_model.jsonl"
KILLED = FIXTURES / "killed.jsonl"
NEW_SESSION = FIXTURES / "new_session.jsonl"


def parse_all(harness: AgyHarness, text: str) -> list[Event]:
    return [event for line in text.splitlines() for event in harness.parse_line(line)]


def outcome(error: str, status: str = "ERROR") -> str:
    return json.dumps({"event": "result", "result": {"status": status, "error": error}})


def step(step_type: str, index: int, state: str, **fields: Any) -> str:
    update = {"step_type": step_type, "step_index": index, "state": state, **fields}
    return json.dumps({"event": "step_update", "step_update": update})


def agent(index: int, text: str = "", usage: dict[str, int] | None = None) -> str:
    fields: dict[str, Any] = {}
    if text:
        fields["text_delta"] = text
    if usage is not None:
        fields["usage"] = usage
    return step("agent_response", index, "DONE", **fields)


def test_command_names_model_and_conversation_and_puts_the_prompt_last() -> None:
    job = Job(provider="agy", model="gemini-4-neon-high", prompt="/do it", workdir="/tmp")
    harness = AgyHarness()
    assert harness.command(job) == [
        "agy",
        "--no-server",
        "--dangerously-skip-permissions",
        "--mode",
        "auto",
        "--output-format",
        "stream-json",
        "--model",
        "gemini-4-neon-high",
        "--disable-slash-commands",
        "-p",
        "/do it",
    ]
    resumed = Job(
        provider="agy",
        model="gemini-4-neon-low",
        prompt="hi",
        workdir="/tmp",
        session_id="conv_1",
    )
    argv = harness.command(resumed)
    assert argv[argv.index("--conversation") + 1] == "conv_1"
    assert argv[argv.index("--model") + 1] == "gemini-4-neon-low"


def test_default_model_comes_from_settings() -> None:
    assert AgyHarness.default_model == settings.harness.agy.default_model == "gemini-4-neon-high"


def test_tool_allow_list_is_unsupported_and_not_retryable() -> None:
    harness = AgyHarness()
    harness.validate_job(Job(provider="agy", prompt="hi", workdir="/tmp"))
    with pytest.raises(UnsupportedJobTools) as exc:
        harness.validate_job(Job(provider="agy", prompt="hi", workdir="/tmp", tools=["Read"]))
    assert exc.value.retryable is False


def test_new_session_command_and_its_answer() -> None:
    harness = AgyHarness()
    assert harness.new_session_command("/w") == [
        "agy",
        "--no-server",
        "--output-format",
        "stream-json",
        "--input-format",
        "stream-json",
    ]
    assert harness.parse_session(NEW_SESSION.read_text()) == "735856fa-866b-47bc-a630-49119046e513"
    with pytest.raises(ValueError, match="no session in:"):
        harness.parse_session('{"event": "result", "result": {"status": "ERROR"}}')
    with pytest.raises(ValueError, match="no session in:"):
        harness.parse_session("not json")


def test_compact_command_names_the_model() -> None:
    """Without `--model` agy would compact with the owner's default model."""
    assert AgyHarness().compact_command("conv_1", "gemini-4-neon-low") == [
        "agy",
        "--no-server",
        "--dangerously-skip-permissions",
        "--mode",
        "auto",
        "--output-format",
        "stream-json",
        "--model",
        "gemini-4-neon-low",
        "--conversation",
        "conv_1",
        "-p",
        "/compact",
    ]


def test_environment_sets_agy_compaction_threshold() -> None:
    assert AgyHarness().environment() == {
        "AGY_CLI_AUTO_COMPACT_OVERRIDE": str(settings.job.compact_at_tokens)
    }


def test_captured_tools_stream_becomes_events() -> None:
    harness = AgyHarness()
    events = parse_all(harness, TOOLS.read_text())
    assert [e.kind for e in events] == [
        EventKind.SESSION,
        EventKind.AI,
        EventKind.TOOL,
        EventKind.AI,
        EventKind.TOOL,
        EventKind.AI,
        EventKind.FINISHED,
    ]
    session, turn1, tool1, turn2, tool2, turn3, finished = events
    assert session.session_id == "b0dbe869-ea48-4f86-b491-a2d4fc9b3394"
    assert all(e.session_id == session.session_id for e in events)
    assert turn1.tool_calls[0].id == "2"
    assert turn1.tool_calls[0].name == "read_file"
    assert turn1.tool_calls[0].args == {"Path": "/work/notes.txt"}
    assert turn1.usage == Tokens(input=12912, output=263)
    assert tool1.tool_call_id == "2" and tool1.content == "2 lines, 11 bytes" and not tool1.error
    assert turn2.tool_calls[0].name == "run_command"
    assert turn2.usage is not None and turn2.usage.input == 2521 and turn2.usage.cache_read == 10687
    # the shell command exited 1, but as DONE it is not a failed tool call
    assert not tool2.error and "exited with code 1" in tool2.content
    assert turn3.content.startswith("Done — I read")
    assert finished.usage == Tokens(input=17649, output=441, cache_read=21846)
    assert finished.cost_usd == 0.0


def test_two_parallel_calls_with_one_failing() -> None:
    events = parse_all(AgyHarness(), FAILED_TOOL.read_text())
    assert [e.kind for e in events] == [
        EventKind.SESSION,
        EventKind.AI,
        EventKind.TOOL,
        EventKind.TOOL,
        EventKind.AI,
        EventKind.FINISHED,
    ]
    _, turn, ok, bad, final, _finished = events
    assert [c.id for c in turn.tool_calls] == ["2", "3"]
    paths = [c.args["Path"] for c in turn.tool_calls]
    assert paths == ["/work/notes.txt", "/work/no-such-file.txt"]
    assert ok.tool_call_id == "2" and not ok.error and ok.content == "2 lines, 11 bytes"
    assert bad.tool_call_id == "3" and bad.error and bad.content == "file does not exist"
    assert final.content is not None and final.content.startswith("The first line of")
    assert final.usage == Tokens(input=2604, output=134, cache_read=10685)


def test_subagent_is_a_tool_call_with_its_info_as_args() -> None:
    events = parse_all(AgyHarness(), SUBAGENT.read_text())
    assert [e.kind for e in events] == [
        EventKind.SESSION,
        EventKind.AI,
        EventKind.TOOL,
        EventKind.AI,
        EventKind.AI,
        EventKind.FINISHED,
    ]
    _, turn, tool, started, answer, _finished = events
    assert turn.tool_calls[0].id == "2"
    assert turn.tool_calls[0].name == "invoke_subagent"
    assert turn.tool_calls[0].args["subagents"][0]["type_name"] == "research"
    assert tool.tool_call_id == "2" and tool.name == "invoke_subagent" and not tool.error
    assert started.content.startswith("Started a helper agent")
    assert "second line" in answer.content


def test_long_command_stream_becomes_events() -> None:
    events = parse_all(AgyHarness(), LONG_COMMAND.read_text())
    assert [e.kind for e in events] == [
        EventKind.SESSION,
        EventKind.AI,
        EventKind.TOOL,
        EventKind.AI,
        EventKind.AI,
        EventKind.FINISHED,
    ]
    _, turn, tool, running, printed, finished = events
    assert turn.tool_calls[0].name == "run_command"
    assert "woke" in tool.content and not tool.error
    assert running.content.startswith("The command is running in the background")
    assert printed.content == "It printed:\n\n```\nwoke\n```\n"
    assert finished.usage == Tokens(input=18207, output=689, cache_read=22186)


def test_a_call_ending_after_its_turn_becomes_a_tool_event_at_once() -> None:
    """A long command goes to the background: the next turn goes out first,
    and the call's ending line, when it comes later, is a `tool` at once."""
    harness = AgyHarness()
    usage = {"input_tokens": 100, "output_tokens": 10}
    lines = [
        step("agent_response", 1, "DONE", usage=usage),
        step(
            "tool",
            2,
            "ACTIVE",
            tool_name="run_command",
            tool_info={"parameters": {"CommandLine": "sleep 45; echo woke"}},
        ),
        step("agent_response", 3, "DONE", text_delta="running in the background\n", usage=usage),
        step(
            "tool",
            2,
            "DONE",
            tool_name="run_command",
            tool_info={
                "parameters": {"CommandLine": "sleep 45; echo woke"},
                "output": "Duration: 45s\nwoke\n",
            },
        ),
        step("agent_response", 4, "DONE", text_delta="it printed woke\n", usage=usage),
        json.dumps({"event": "result", "result": {"status": "SUCCESS"}}),
    ]
    events = parse_all(harness, "\n".join(lines))
    assert [e.kind for e in events] == [
        EventKind.AI,
        EventKind.TOOL,
        EventKind.AI,
        EventKind.AI,
        EventKind.FINISHED,
    ]
    turn, late, running, printed, _finished = events
    assert [c.id for c in turn.tool_calls] == ["2"]  # the call was on its own turn
    assert late.tool_call_id == "2" and late.content == "Duration: 45s\nwoke\n"
    assert running.tool_calls == [] and running.content == "running in the background\n"
    assert printed.content == "it printed woke\n"


def test_compacted_totals_include_the_checkpoint_but_the_event_carries_no_usage() -> None:
    events = parse_all(AgyHarness(), COMPACTED.read_text())
    assert [e.kind for e in events] == [
        EventKind.SESSION,
        EventKind.AI,
        EventKind.TOOL,
        EventKind.AI,
        EventKind.TOOL,
        EventKind.AI,
        EventKind.TOOL,
        EventKind.AI,
        EventKind.TOOL,
        EventKind.AI,
        EventKind.TOOL,
        EventKind.COMPACTION,
        EventKind.AI,
        EventKind.TOOL,
        EventKind.AI,
        EventKind.TOOL,
        EventKind.AI,
        EventKind.TOOL,
        EventKind.AI,
        EventKind.FINISHED,
    ]
    compaction = next(e for e in events if e.kind == EventKind.COMPACTION)
    assert compaction.content == "agy compacted its context"
    assert compaction.usage is None
    finished = events[-1]
    # includes the checkpoint's 3994 input / 932 output / 25527 cache-read tokens
    assert finished.usage == Tokens(input=53100, output=2056, cache_read=147685)
    ledger = Ledger()
    for event in events:
        ledger.add(event)
    assert ledger.tokens == finished.usage


def test_resumed_totals_are_this_runs_only() -> None:
    """`result.usage` counts the whole conversation (20009 input here); this
    run's one step used 2360."""
    events = parse_all(AgyHarness(), RESUMED.read_text())
    assert [e.kind for e in events] == [
        EventKind.SESSION,
        EventKind.AI,
        EventKind.FINISHED,
    ]
    _, turn, finished = events
    assert turn.content == "beta\n"
    assert finished.usage == Tokens(input=2360, output=39, cache_read=11326)


def test_a_steps_usage_is_counted_once() -> None:
    harness = AgyHarness()
    line = agent(1, "hi", {"input_tokens": 100, "output_tokens": 10})
    events = parse_all(harness, f"{line}\n{line}\n{outcome('', 'SUCCESS')}")
    assert [e.kind for e in events] == [EventKind.AI, EventKind.FINISHED]
    assert events[0].usage == Tokens(input=100, output=10)
    assert events[-1].usage == Tokens(input=100, output=10)


def test_bad_model_raises_a_provider_error() -> None:
    with pytest.raises(ProviderError, match=r"agy ended with ERROR:.*gemini-9-nope"):
        parse_all(AgyHarness(), BAD_MODEL.read_text())


def test_killed_stream_end_of_stream_flushes_the_turn_without_finished() -> None:
    harness = AgyHarness()
    events = parse_all(harness, KILLED.read_text())
    assert [e.kind for e in events] == [EventKind.SESSION]
    tail = harness.end_of_stream()
    assert [e.kind for e in tail] == [EventKind.AI]
    assert [c.name for c in tail[0].tool_calls] == ["run_command"]  # started, never ended
    assert tail[0].usage == Tokens(input=12906, output=352)
    assert harness.end_of_stream() == []


@pytest.mark.parametrize(
    ("error", "wait"),
    [
        (
            "RESOURCE_EXHAUSTED: quota exceeded, resets in 2h15m30s",
            timedelta(hours=2, minutes=15, seconds=30),
        ),
        ("429 rate limit: quota resets after 44m27s", timedelta(minutes=44, seconds=27)),
        ("you have exhausted your capacity; reset after 58.2s", timedelta(seconds=58.2)),
    ],
)
def test_quota_error_with_a_reset_time_is_rate_limited(error: str, wait: timedelta) -> None:
    before = datetime.now(UTC)
    with pytest.raises(RateLimited) as exc:
        AgyHarness().parse_line(outcome(error))
    after = datetime.now(UTC)
    assert before + wait <= exc.value.resets_at <= after + wait


def test_quota_error_without_a_time_is_a_provider_error() -> None:
    with pytest.raises(ProviderError, match="agy ended with ERROR: quota exceeded"):
        AgyHarness().parse_line(outcome("quota exceeded, try again later"))


def test_a_duration_without_quota_words_is_a_provider_error() -> None:
    with pytest.raises(ProviderError, match="agy ended with ERROR: boom"):
        AgyHarness().parse_line(outcome("boom, resets in 44m27s"))


def test_init_is_once_and_ignored_steps_say_nothing() -> None:
    harness = AgyHarness()
    init = '{"event": "init", "conversation_id": "conv_1", "init": {}}'
    (session,) = harness.parse_line(init)
    assert session.kind == EventKind.SESSION and session.session_id == "conv_1"
    assert harness.parse_line(init) == []
    for step_type in ("user_input", "system_message", "error_message"):
        assert harness.parse_line(step(step_type, 9, "DONE")) == []


def test_lines_without_a_rule_become_unknown_events_with_the_text() -> None:
    harness = AgyHarness()
    assert harness.parse_line("") == [] and harness.parse_line("\n") == []
    (noise,) = harness.parse_line("plugin loaded: foo\n")
    assert noise.kind == EventKind.UNKNOWN and noise.content == "plugin loaded: foo"
    (novel_event,) = harness.parse_line('{"event": "something_new", "foo": 1}')
    assert novel_event.kind == EventKind.UNKNOWN and novel_event.raw["event"] == "something_new"
    (novel_step,) = harness.parse_line(step("mystery_step", 3, "DONE"))
    assert novel_step.kind == EventKind.UNKNOWN
    assert novel_step.raw["step_update"]["step_type"] == "mystery_step"
    (shapeless,) = harness.parse_line('{"foo": 1}')
    assert shapeless.kind == EventKind.UNKNOWN and shapeless.content == '{"foo": 1}'
