import json
import sys
from datetime import UTC, datetime
from typing import Any

import pytest

from agentic_factory.event import Event, EventKind
from agentic_factory.failure import (
    CoderNotFound,
    ContextPressure,
    ProviderError,
    RateLimited,
    SessionNotCreated,
    UnsupportedJobTools,
)
from agentic_factory.job.coders.codex.harness import CodexHarness
from agentic_factory.job.contract import Job
from agentic_factory.settings.load import settings
from agentic_factory.tokens import Tokens


def line(method: str, params: dict[str, Any]) -> str:
    return json.dumps({"jsonrpc": "2.0", "method": method, "params": params})


def usage_update(thread_id: str, n: int, turn_id: str = "turn_1") -> str:
    return line(
        "thread/tokenUsage/updated",
        {
            "threadId": thread_id,
            "turnId": turn_id,
            "tokenUsage": {
                "last": {
                    "inputTokens": 100 * n,
                    "cachedInputTokens": 30 * n,
                    "outputTokens": 10 * n,
                    "reasoningOutputTokens": 2 * n,
                    "cacheWriteInputTokens": 5 * n,
                    "totalTokens": 110 * n,
                },
                "total": {
                    "inputTokens": 100 * n,
                    "cachedInputTokens": 30 * n,
                    "outputTokens": 10 * n,
                    "reasoningOutputTokens": 2 * n,
                    "cacheWriteInputTokens": 5 * n,
                    "totalTokens": 110 * n,
                },
            },
        },
    )


def agent_message(thread_id: str, text: str, item_id: str = "item_1") -> str:
    return line(
        "item/completed",
        {
            "threadId": thread_id,
            "turnId": "turn_1",
            "completedAtMs": 1790778775000,
            "item": {"id": item_id, "type": "agentMessage", "text": text},
        },
    )


def command_item(
    thread_id: str,
    command: str,
    item_id: str = "cmd_1",
    status: str = "completed",
    exit_code: int | None = 0,
    output: str | None = "hi\n",
) -> str:
    return line(
        "item/completed",
        {
            "threadId": thread_id,
            "turnId": "turn_1",
            "completedAtMs": 1790778776000,
            "item": {
                "id": item_id,
                "type": "commandExecution",
                "command": command,
                "commandActions": [],
                "cwd": "/tmp",
                "status": status,
                "exitCode": exit_code,
                "aggregatedOutput": output,
            },
        },
    )


def turn_completed(thread_id: str, status: str = "completed", error: Any = None) -> str:
    turn: dict[str, Any] = {"id": "turn_1", "items": [], "status": status}
    if error is not None:
        turn["error"] = error
    return line(
        "turn/completed",
        {"threadId": thread_id, "turn": {**turn, "completedAt": 1790778780}},
    )


def parse_all(harness: CodexHarness, lines: list[str]) -> list[Event]:
    return [event for text in lines for event in harness.parse_line(text)]


def test_command_runs_the_bridge_with_session_model_and_prompt() -> None:
    job = Job(provider="codex", model="gpt-5", prompt="hi", workdir="/tmp", session_id="thr_1")
    argv = CodexHarness().command(job)
    assert argv[:4] == [sys.executable, "-m", "agentic_factory.job.coders.codex.bridge", "run"]
    assert "--submit" not in argv
    assert argv[-4:] == ["--", "thr_1", "gpt-5", "hi"]


def test_command_adds_submit_only_when_the_job_wants_the_submit_tool() -> None:
    job = Job(provider="codex", model="", prompt="hi", workdir="/tmp", session_id="thr_1")
    assert "--submit" not in CodexHarness().command(job)
    asked = CodexHarness().command(job.model_copy(update={"submit_with_tool": True}))
    assert asked[4] == "--submit" and asked[-4:] == ["--", "thr_1", "", "hi"]


def test_default_model_comes_from_settings() -> None:
    assert CodexHarness.default_model == settings.harness.codex.default_model


def test_tool_allow_list_is_unsupported_and_not_retryable() -> None:
    harness = CodexHarness()
    harness.validate_job(Job(provider="codex", prompt="hi", workdir="/tmp"))
    with pytest.raises(UnsupportedJobTools) as exc:
        harness.validate_job(Job(provider="codex", prompt="hi", workdir="/tmp", tools=["Read"]))
    assert exc.value.retryable is False


def test_session_commands_create_compact_and_answer() -> None:
    harness = CodexHarness()
    prefix = [sys.executable, "-m", "agentic_factory.job.coders.codex.bridge"]
    assert harness.new_session_command("/w") == [*prefix, "create"]
    assert harness.compact_command("thr_1", "any-model") == [*prefix, "compact", "thr_1"]
    assert harness.parse_session('{"thread": {"id": "thr_1"}}') == "thr_1"
    assert harness.parse_session('{"threadId": "thr_2"}') == "thr_2"
    assert harness.parse_session("thr_3\n") == "thr_3"
    with pytest.raises(ValueError, match="no session"):
        harness.parse_session('{"error": "boom"}')
    with pytest.raises(ValueError, match="no session"):
        harness.parse_session("")


def test_two_model_requests_are_counted_once_each() -> None:
    harness = CodexHarness()
    events = parse_all(
        harness,
        [
            line("thread/started", {"thread": {"id": "thr_1"}}),
            agent_message("thr_1", "working "),
            usage_update("thr_1", 1),
            command_item("thr_1", "echo hi"),
            agent_message("thr_1", "done", item_id="item_2"),
            usage_update("thr_1", 2),
            usage_update("thr_1", 2),  # the same totals, delivered twice
            turn_completed("thr_1"),
        ],
    )
    kinds = [e.kind for e in events]
    assert kinds == [
        EventKind.SESSION,
        EventKind.AI,
        EventKind.TOOL,
        EventKind.AI,
        EventKind.FINISHED,
    ]
    session, first, tool, second, finished = events
    assert session.session_id == "thr_1"
    assert all(e.session_id == "thr_1" for e in events)

    assert first.usage == Tokens(input=65, output=10, cache_read=30, cache_write=5)
    assert first.content == "working "
    assert first.tool_calls == []
    assert second.usage == Tokens(input=130, output=20, cache_read=60, cache_write=10)
    assert second.content == "done"
    assert [c.name for c in second.tool_calls] == ["exec"]
    assert second.tool_calls[0].args == {"command": "echo hi"}

    assert tool.tool_call_id == second.tool_calls[0].id
    assert tool.name == "exec" and tool.content == "hi\n" and not tool.error

    # the duplicate totals delivered nothing, so nothing is counted twice
    assert finished.usage == Tokens(input=195, output=30, cache_read=90, cache_write=15)
    assert finished.cost_usd == 0.0

    # every delivered call is reported on exactly one ai event
    reported = [c.id for e in events if e.kind == EventKind.AI for c in e.tool_calls]
    assert reported == [tool.tool_call_id]


def test_standalone_line_with_thread_id_needs_no_prior_session() -> None:
    harness = CodexHarness()
    (tool,) = harness.parse_line(command_item("thr_9", "echo hi"))
    assert tool.kind == EventKind.TOOL and tool.session_id == "thr_9"


def test_lines_from_another_thread_stay_unknown() -> None:
    harness = CodexHarness()
    harness.parse_line(line("thread/started", {"thread": {"id": "thr_1"}}))
    (event,) = harness.parse_line(command_item("thr_2", "echo hi"))
    assert event.kind == EventKind.UNKNOWN and event.session_id == "thr_1"
    assert "thr_2" in event.content


def test_unknown_and_malformed_lines_stay_debuggable() -> None:
    harness = CodexHarness()
    assert harness.parse_line("") == [] and harness.parse_line("\n") == []
    (noise,) = harness.parse_line("plugin loaded: foo\n")
    assert noise.kind == EventKind.UNKNOWN and noise.content == "plugin loaded: foo"
    (novel,) = harness.parse_line(line("thread/somethingNew", {"threadId": "thr_1"}))
    assert novel.kind == EventKind.UNKNOWN and novel.raw["method"] == "thread/somethingNew"
    (broken,) = harness.parse_line('{"method": "item/completed", "params": {"threadId": "thr_1"}}')
    assert broken.kind == EventKind.UNKNOWN  # no item: malformed
    (response,) = harness.parse_line('{"jsonrpc": "2.0", "id": 3, "result": {}}')
    assert response.kind == EventKind.UNKNOWN  # a response: nothing to dispatch on


def test_stream_noise_is_swallowed_not_unknown() -> None:
    harness = CodexHarness()
    harness.parse_line(line("thread/started", {"thread": {"id": "thr_1"}}))
    assert harness.parse_line(line("item/started", {"threadId": "thr_1"})) == []
    assert harness.parse_line(line("turn/started", {"threadId": "thr_1"})) == []
    assert harness.parse_line(line("item/agentMessage/delta", {"threadId": "thr_1"})) == []


def test_nonzero_tool_exit_is_an_error() -> None:
    harness = CodexHarness()
    harness.parse_line(line("thread/started", {"thread": {"id": "thr_1"}}))
    (tool,) = harness.parse_line(command_item("thr_1", "false", exit_code=1, output="boom\n"))
    assert tool.kind == EventKind.TOOL and tool.error and tool.content == "boom\n"


def test_failed_mcp_tool_call_is_an_error() -> None:
    harness = CodexHarness()
    (tool,) = harness.parse_line(
        line(
            "item/completed",
            {
                "threadId": "thr_1",
                "turnId": "turn_1",
                "completedAtMs": 1790778776000,
                "item": {
                    "id": "mcp_1",
                    "type": "mcpToolCall",
                    "server": "factory",
                    "tool": "submit",
                    "arguments": {"payload": "{}"},
                    "status": "failed",
                    "error": {"message": "invalid: no report"},
                },
            },
        )
    )
    assert tool.kind == EventKind.TOOL and tool.error
    assert tool.name == "factory/submit" and tool.content == "invalid: no report"
    assert tool.tool_call_id == "mcp_1"


def test_declined_command_and_failed_patch_are_errors() -> None:
    harness = CodexHarness()
    (declined,) = harness.parse_line(
        command_item("thr_1", "rm -rf /", status="declined", exit_code=None, output=None)
    )
    assert declined.error
    (patch,) = harness.parse_line(
        line(
            "item/completed",
            {
                "threadId": "thr_1",
                "turnId": "turn_1",
                "completedAtMs": 1790778776000,
                "item": {
                    "id": "patch_1",
                    "type": "fileChange",
                    "changes": [{"kind": "add", "path": "a.txt", "diff": "@@@"}],
                    "status": "failed",
                },
            },
        )
    )
    assert patch.error and patch.name == "apply_patch" and "a.txt" in patch.content


def test_terminal_statuses_map_to_typed_failures() -> None:
    harness = CodexHarness()
    with pytest.raises(ContextPressure, match="context"):
        harness.parse_line(
            turn_completed(
                "thr_1",
                status="failed",
                error={"message": "context full", "codexErrorInfo": "contextWindowExceeded"},
            )
        )
    with pytest.raises(ProviderError, match="denied"):
        harness.parse_line(
            turn_completed(
                "thr_1",
                status="failed",
                error={"message": "denied", "codexErrorInfo": "unauthorized"},
            )
        )
    with pytest.raises(ProviderError, match="limit"):
        harness.parse_line(
            turn_completed(
                "thr_1",
                status="failed",
                error={"message": "limit hit", "codexErrorInfo": "usageLimitExceeded"},
            )
        )


def test_usage_limit_with_a_known_reset_is_rate_limited() -> None:
    harness = CodexHarness()
    resets_at = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
    harness.parse_line(
        line(
            "account/rateLimits/updated",
            {
                "rateLimits": {
                    "primary": {
                        "usedPercent": 100,
                        "resetsAt": resets_at.timestamp(),
                        "windowDurationMins": 60,
                    }
                }
            },
        )
    )
    with pytest.raises(RateLimited) as exc:
        harness.parse_line(
            turn_completed(
                "thr_1",
                status="failed",
                error={"message": "limit hit", "codexErrorInfo": "usageLimitExceeded"},
            )
        )
    assert exc.value.resets_at == resets_at


def test_temporary_error_notifications_pass_and_terminal_ones_raise() -> None:
    harness = CodexHarness()
    assert (
        harness.parse_line(
            line(
                "error",
                {
                    "threadId": "thr_1",
                    "turnId": "turn_1",
                    "willRetry": True,
                    "error": {"message": "blip", "codexErrorInfo": "internalServerError"},
                },
            )
        )
        == []
    )
    with pytest.raises(ProviderError, match="blip"):
        harness.parse_line(
            line(
                "error",
                {
                    "threadId": "thr_1",
                    "turnId": "turn_1",
                    "willRetry": False,
                    "error": {"message": "blip", "codexErrorInfo": "internalServerError"},
                },
            )
        )


def test_factory_errors_map_to_existing_classes() -> None:
    harness = CodexHarness()
    with pytest.raises(CoderNotFound) as missing:
        harness.parse_line(
            line("factory/error", {"kind": "coder_not_found", "message": "no codex"})
        )
    assert missing.value.retryable is False
    with pytest.raises(SessionNotCreated):
        harness.parse_line(line("factory/error", {"kind": "session_not_found"}))
    with pytest.raises(ProviderError, match="weird"):
        harness.parse_line(line("factory/error", {"kind": "weird", "message": "weird"}))


def test_end_of_stream_never_invents_success() -> None:
    harness = CodexHarness()
    events = parse_all(
        harness, [agent_message("thr_1", "half an answer"), usage_update("thr_1", 1)]
    )
    assert [e.kind for e in events] == [EventKind.AI]
    assert harness.end_of_stream() == []
    assert harness.parse_line(turn_completed("thr_1"))[-1].kind == EventKind.FINISHED


def test_finished_without_usage_leaves_totals_unknown() -> None:
    harness = CodexHarness()
    (finished,) = harness.parse_line(turn_completed("thr_1"))
    assert finished.kind == EventKind.FINISHED and finished.usage is None


def test_leftover_text_flushes_as_an_ai_without_usage_before_finished() -> None:
    harness = CodexHarness()
    harness.parse_line(agent_message("thr_1", "final words", item_id="item_9"))
    events = harness.parse_line(turn_completed("thr_1"))
    assert [e.kind for e in events] == [EventKind.AI, EventKind.FINISHED]
    assert events[0].content == "final words" and events[0].usage is None
    assert events[1].usage is None
