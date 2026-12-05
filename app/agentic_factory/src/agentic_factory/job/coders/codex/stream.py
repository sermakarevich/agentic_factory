"""Wire shapes of the Codex App Server notifications the bridge passes through.

Each stdout line of the bridge is one server-to-client JSON-RPC notification,
unchanged: `{"jsonrpc": "2.0", "method": "<area>/<name>", "params": {...}}`.
Only the pieces the harness turns into events are modeled here; the rest is
read off the raw dicts so protocol additions do not break parsing.
"""

import json
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel

from agentic_factory.event import ToolCall
from agentic_factory.tokens import Tokens

THREAD_STARTED = "thread/started"
THREAD_RESUMED = "thread/resumed"
ITEM_COMPLETED = "item/completed"
TOKEN_USAGE_UPDATED = "thread/tokenUsage/updated"
TURN_COMPLETED = "turn/completed"
ERROR = "error"
FACTORY_ERROR = "factory/error"
RATE_LIMITS_UPDATED = "account/rateLimits/updated"

IGNORED_METHODS = frozenset(
    {
        "item/started",
        "turn/started",
        "hook/started",
        "hook/completed",
        "item/agentMessage/delta",
        "item/plan/delta",
        "item/reasoning/summaryTextDelta",
        "item/reasoning/summaryPartAdded",
        "item/reasoning/textDelta",
        "command/exec/outputDelta",
        "process/outputDelta",
        "item/commandExecution/outputDelta",
        "item/commandExecution/terminalInteraction",
        "item/fileChange/outputDelta",
        "item/fileChange/patchUpdated",
        "item/mcpToolCall/progress",
        "item/autoApprovalReview/started",
        "item/autoApprovalReview/completed",
        "autoApprovalReview/strictReviewRequired",
        "serverRequest/resolved",
        "turn/diff/updated",
        "turn/plan/updated",
        "turn/moderationMetadata",
        "thread/status/changed",
        "thread/queue/changed",
        "thread/compacted",
        "thread/readState/changed",
        "thread/name/updated",
        "thread/attachment/updated",
        "thread/goal/updated",
        "thread/goal/cleared",
        "thread/prediction/updated",
        "model/rerouted",
        "model/safetyBuffering/updated",
        "model/verification",
        "warning",
        "guardianWarning",
        "configWarning",
        "deprecationNotice",
        "account/updated",
        "app/list/updated",
        "fs/changed",
        "mcpServer/startupStatus/updated",
    }
)

AGENT_MESSAGE = "agentMessage"
COMMAND_EXECUTION = "commandExecution"
FILE_CHANGE = "fileChange"
MCP_TOOL_CALL = "mcpToolCall"
DYNAMIC_TOOL_CALL = "dynamicToolCall"
WEB_SEARCH = "webSearch"


class TokenUsageBreakdown(BaseModel):
    """One side (`last` or `total`) of `thread/tokenUsage/updated`."""

    cachedInputTokens: int = 0
    inputTokens: int
    outputTokens: int
    reasoningOutputTokens: int = 0
    cacheWriteInputTokens: int = 0
    totalTokens: int = 0


class ThreadTokenUsage(BaseModel):
    """The usage of `thread/tokenUsage/updated`: this request and the thread."""

    last: TokenUsageBreakdown
    total: TokenUsageBreakdown
    modelContextWindow: int | None = None


def to_tokens(usage: TokenUsageBreakdown) -> Tokens:
    """Split input into the factory's three counters. Output includes reasoning."""
    return Tokens(
        input=max(usage.inputTokens - usage.cachedInputTokens - usage.cacheWriteInputTokens, 0),
        output=usage.outputTokens,
        cache_read=usage.cachedInputTokens,
        cache_write=usage.cacheWriteInputTokens,
    )


def usage_key(usage: TokenUsageBreakdown) -> tuple[int, ...]:
    """The cumulative total as a comparable key: a repeated key means the same
    totals were delivered twice, and the duplicate must not be counted again."""
    return (
        usage.totalTokens,
        usage.inputTokens,
        usage.outputTokens,
        usage.cachedInputTokens,
        usage.reasoningOutputTokens,
        usage.cacheWriteInputTokens,
    )


def thread_id_of(method: str, params: dict[str, Any]) -> str:
    """The thread a notification belongs to: `threadId`, or the thread object
    of a start/resume notification."""
    if method in (THREAD_STARTED, THREAD_RESUMED):
        thread = params.get("thread")
        if isinstance(thread, dict):
            thread_id = thread.get("id")
            if isinstance(thread_id, str):
                return thread_id
    thread_id = params.get("threadId")
    return thread_id if isinstance(thread_id, str) else ""


def event_at(method: str, params: dict[str, Any]) -> datetime | None:
    """The time a notification carries, when it carries one."""
    if method == ITEM_COMPLETED:
        stamp = params.get("completedAtMs")
        if isinstance(stamp, (int, float)) and not isinstance(stamp, bool):
            return datetime.fromtimestamp(stamp / 1000, tz=UTC)
        return None
    if method == TURN_COMPLETED:
        turn = params.get("turn")
        if isinstance(turn, dict):
            stamp = turn.get("completedAt")
            if isinstance(stamp, (int, float)) and not isinstance(stamp, bool):
                return datetime.fromtimestamp(stamp, tz=UTC)
    return None


def agent_text(item: dict[str, Any]) -> str | None:
    """The model text of an `agentMessage` item; None for any other item."""
    if item.get("type") != AGENT_MESSAGE:
        return None
    text = item.get("text")
    return text if isinstance(text, str) else ""


def tool_call_of(item: dict[str, Any]) -> ToolCall | None:
    """The normalized call of a tool-outcome item; None when the item is not a
    tool outcome (text, reasoning, plans, echoes). `functionCallOutput` is an
    echo of a call its own typed item already reported, so it is skipped."""
    call_id = item.get("id")
    if not isinstance(call_id, str) or not call_id:
        return None
    match item.get("type"):
        case "commandExecution":
            command = item.get("command")
            args: dict[str, Any] = {"command": command if isinstance(command, str) else ""}
            call: ToolCall | None = ToolCall(id=call_id, name="exec", args=args)
        case "fileChange":
            call = ToolCall(id=call_id, name="apply_patch", args={"files": _changed_paths(item)})
        case "mcpToolCall":
            server, tool = item.get("server"), item.get("tool")
            name = f"{server}/{tool}" if isinstance(server, str) else str(tool)
            call = ToolCall(id=call_id, name=name, args=_args_of(item.get("arguments")))
        case "dynamicToolCall":
            tool, namespace = item.get("tool"), item.get("namespace")
            name = f"{namespace}/{tool}" if isinstance(namespace, str) and namespace else str(tool)
            call = ToolCall(id=call_id, name=name, args=_args_of(item.get("arguments")))
        case "webSearch":
            query = item.get("query")
            call = ToolCall(
                id=call_id,
                name="web_search",
                args={"query": query if isinstance(query, str) else ""},
            )
        case _:
            call = None
    return call


def tool_outcome(item: dict[str, Any]) -> tuple[str, bool] | None:
    """The `(content, error)` of a tool-outcome item; None for other items."""
    match item.get("type"):
        case "commandExecution":
            return _command_outcome(item)
        case "fileChange":
            status = item.get("status")
            paths = _changed_paths(item)
            summary = "; ".join(paths) if paths else "no changes"
            return summary, status != "completed"
        case "mcpToolCall":
            status = item.get("status")
            error = item.get("error")
            message = error.get("message") if isinstance(error, dict) else ""
            content = _mcp_text(item.get("result")) or (message if isinstance(message, str) else "")
            return content, status == "failed" or isinstance(error, dict)
        case "dynamicToolCall":
            status = item.get("status")
            content = _dynamic_text(item.get("contentItems"))
            failed = status == "failed" or item.get("success") is False
            return content, failed
        case "webSearch":
            return _json_text(item.get("results")), False
        case _:
            return None


def reset_at_of(params: dict[str, Any]) -> datetime | None:
    """When the reported rate-limit window lifts, from a rolling
    `account/rateLimits/updated` snapshot; None when it names no reset."""
    rate_limits = params.get("rateLimits")
    if not isinstance(rate_limits, dict):
        return None
    for key in ("primary", "secondary"):
        window = rate_limits.get(key)
        if not isinstance(window, dict):
            continue
        resets_at = window.get("resetsAt")
        if isinstance(resets_at, (int, float)) and not isinstance(resets_at, bool):
            return datetime.fromtimestamp(resets_at, tz=UTC)
    return None


def error_info_of(error: dict[str, Any]) -> str:
    """The `codexErrorInfo` variant name (`contextWindowExceeded`, ...), or ""
    when the error carries none."""
    info = error.get("codexErrorInfo")
    if isinstance(info, str):
        return info
    if isinstance(info, dict) and len(info) == 1:
        key = next(iter(info))
        return key if isinstance(key, str) else ""
    return ""


def _changed_paths(item: dict[str, Any]) -> list[str]:
    changes = item.get("changes")
    if not isinstance(changes, list):
        return []
    paths = [change.get("path") for change in changes if isinstance(change, dict)]
    return [path for path in paths if isinstance(path, str)]


def _args_of(arguments: Any) -> dict[str, Any]:
    if isinstance(arguments, dict):
        return {str(key): value for key, value in arguments.items()}
    return {"arguments": arguments}


def _command_outcome(item: dict[str, Any]) -> tuple[str, bool]:
    status = item.get("status")
    exit_code = item.get("exitCode")
    output = item.get("aggregatedOutput")
    content = output if isinstance(output, str) else ""
    failed = status != "completed" or (
        isinstance(exit_code, int) and not isinstance(exit_code, bool) and exit_code != 0
    )
    if not content and failed:
        command = item.get("command")
        detail = f"exit {exit_code}" if isinstance(exit_code, int) else str(status)
        content = f"{command}: {detail}" if isinstance(command, str) else detail
    return content, failed


def _mcp_text(result: Any) -> str:
    if not isinstance(result, dict):
        return ""
    content = result.get("content")
    if not isinstance(content, list):
        return ""
    return "\n".join(text for text in (_entry_text(entry) for entry in content) if text)


def _dynamic_text(content_items: Any) -> str:
    if not isinstance(content_items, list):
        return ""
    return "\n".join(text for text in (_entry_text(entry) for entry in content_items) if text)


def _entry_text(entry: Any) -> str:
    if isinstance(entry, dict):
        text = entry.get("text")
        if isinstance(text, str):
            return text
    return ""


def _json_text(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return str(value)
