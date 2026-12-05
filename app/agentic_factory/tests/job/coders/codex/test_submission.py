"""Focused tests for the codex `factory.submit` stdio MCP server."""

import asyncio
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from factory_store.store import Store

from agentic_factory.job.coders.codex import submission as server
from agentic_factory.job.submission.schema import submission_schema
from agentic_factory.job.submission.submit import submitted

OUTPUT: dict[str, Any] = {
    "type": "object",
    "properties": {"urls": {"type": "array", "items": {"type": "string"}}},
    "required": ["urls"],
}
OTHER_OUTPUT: dict[str, Any] = {
    "type": "object",
    "properties": {"count": {"type": "integer"}},
    "required": ["count"],
}
REPORT: dict[str, Any] = {
    "task": "Fetch the urls.",
    "done": ["urls.json written"],
    "not_done": [],
    "problems": [],
    "verdict": "done",
}


def payload(report: dict[str, Any], output: Any = None) -> dict[str, Any]:
    submission: dict[str, Any] = {"report": report}
    if output is not None:
        submission["output"] = output
    return submission


@pytest.fixture
async def store() -> AsyncIterator[Store]:
    store = Store.from_url("sqlite+aiosqlite:///:memory:")
    await store.create_all()
    await store.start_session("plain", "codex", "m", "/w", "report only")
    await store.save_output_schema("plain", submission_schema(None))
    await store.start_session("s1", "codex", "m", "/w", "fetch")
    await store.save_output_schema("s1", submission_schema(OUTPUT))
    await store.start_session("s2", "codex", "m", "/w", "count")
    await store.save_output_schema("s2", submission_schema(OTHER_OUTPUT))
    yield store
    await store.dispose()


async def ask(
    store: Store,
    session_id: str,
    method: str,
    params: Any = None,
    message_id: Any = 1,
) -> dict[str, Any] | None:
    """One JSON-RPC request through `dispatch`."""
    message: dict[str, Any] = {"jsonrpc": "2.0", "id": message_id, "method": method}
    if params is not None:
        message["params"] = params
    return await server.dispatch(store, session_id, message)


async def call(
    store: Store, session_id: str, arguments: Any, message_id: Any = 1
) -> dict[str, Any]:
    answer = await ask(
        store, session_id, "tools/call", {"name": "submit", "arguments": arguments}, message_id
    )
    assert answer is not None
    return answer


def text_of(answer: dict[str, Any]) -> tuple[str, bool]:
    result = answer["result"]
    return result["content"][0]["text"], result["isError"]


async def test_initialize_echoes_the_protocol_version_and_offers_only_tools(
    store: Store,
) -> None:
    answer = await ask(store, "s1", "initialize", {"protocolVersion": "2025-06-18"})
    assert answer == {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {
            "protocolVersion": "2025-06-18",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "factory", "version": server.SERVER_VERSION},
        },
    }
    assert "://" not in json.dumps(answer)  # no store url or credential on the wire


async def test_notifications_are_answered_with_silence(store: Store) -> None:
    assert await server.dispatch(store, "s1", {"jsonrpc": "2.0", "method": "notif"}) is None
    initialized = {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
    assert await server.dispatch(store, "s1", initialized) is None


async def test_ping_answers_empty(store: Store) -> None:
    assert await ask(store, "s1", "ping") == {"jsonrpc": "2.0", "id": 1, "result": {}}


async def test_tools_list_exposes_one_submit_tool_taking_a_payload_object(
    store: Store,
) -> None:
    answer = await ask(store, "s1", "tools/list")
    assert answer is not None
    assert answer["result"] == {"tools": [server.TOOL]}
    (tool,) = answer["result"]["tools"]
    assert tool["name"] == "submit"
    schema = tool["inputSchema"]
    assert schema["required"] == ["payload"] and schema["additionalProperties"] is False
    assert schema["properties"]["payload"]["required"] == ["report"]


async def test_resource_and_prompt_discovery_answer_empty(store: Store) -> None:
    assert (await ask(store, "s1", "resources/list"))["result"] == {"resources": []}  # type: ignore[index]
    assert (await ask(store, "s1", "resources/templates/list"))["result"] == {  # type: ignore[index]
        "resourceTemplates": []
    }
    assert (await ask(store, "s1", "prompts/list"))["result"] == {"prompts": []}  # type: ignore[index]


async def test_unknown_method_is_not_found(store: Store) -> None:
    answer = await ask(store, "s1", "completion/complete")
    assert answer is not None and answer["error"]["code"] == -32601


async def test_malformed_envelopes_are_rejected(store: Store) -> None:
    answer = await server.dispatch(store, "s1", [1, 2])
    assert answer is not None and answer["error"]["code"] == -32600
    answer = await server.dispatch(store, "s1", {"jsonrpc": "2.0", "id": 7})
    assert answer is not None and answer["error"]["code"] == -32600
    answer = await ask(store, "s1", "tools/call", {"name": "nope", "arguments": {}})
    assert answer is not None and answer["error"]["code"] == -32602


async def test_a_valid_object_payload_is_saved_and_answers_ok(store: Store) -> None:
    answer = await call(store, "s1", {"payload": payload(REPORT, {"urls": ["u"]})})
    assert text_of(answer) == ("ok", False)
    found = await submitted(store, "s1")
    assert found is not None and found.output == {"urls": ["u"]}
    assert found.report.task == "Fetch the urls."


async def test_a_report_only_payload_matches_a_report_only_session(store: Store) -> None:
    answer = await call(store, "plain", {"payload": payload(REPORT)})
    assert text_of(answer) == ("ok", False)
    found = await submitted(store, "plain")
    assert found is not None and found.output is None


async def test_a_json_string_payload_is_accepted(store: Store) -> None:
    arguments = {"payload": json.dumps(payload(REPORT, {"urls": ["u"]}))}
    assert text_of(await call(store, "s1", arguments)) == ("ok", False)
    found = await submitted(store, "s1")
    assert found is not None and found.output == {"urls": ["u"]}


async def test_an_invalid_payload_reports_schema_errors_and_saves_nothing(
    store: Store,
) -> None:
    answer = await call(store, "s1", {"payload": payload(REPORT, {"urls": [1]})})
    text, failed = text_of(answer)
    assert failed and text.startswith("invalid:")
    assert "output.urls[0]" in text
    assert await store.load_report("s1") is None
    assert await store.load_structured_output("s1") is None
    assert await submitted(store, "s1") is None


async def test_a_missing_or_misshapen_payload_is_a_tool_error(store: Store) -> None:
    for arguments in ({}, {"payload": [1, 2]}, {"payload": 42}, {"payload": "{"}):
        text, failed = text_of(await call(store, "s1", arguments))
        assert failed and text, arguments
    assert await submitted(store, "s1") is None


async def test_arbitrary_session_ids_in_arguments_are_refused(store: Store) -> None:
    """The tool is bound to its argv session: a `session_id` argument is rejected."""
    arguments = {"payload": payload(REPORT, {"urls": ["u"]}), "session_id": "s2"}
    text, failed = text_of(await call(store, "s1", arguments))
    assert failed and "payload" in text
    assert await submitted(store, "s1") is None
    assert await submitted(store, "s2") is None


async def test_an_unknown_session_is_a_tool_error(store: Store) -> None:
    answer = await call(store, "nobody", {"payload": payload(REPORT)})
    text, failed = text_of(answer)
    assert failed and "no submission schema is saved for session nobody" in text


async def test_submissions_stay_in_their_bound_session(store: Store) -> None:
    """A payload valid for s2's schema is invalid for the s1-bound server and
    touches neither session's rows."""
    answer = await call(store, "s1", {"payload": payload(REPORT, {"count": 3})})
    assert text_of(answer)[1] is True
    assert await submitted(store, "s1") is None
    assert await submitted(store, "s2") is None
    assert text_of(await call(store, "s1", {"payload": payload(REPORT, {"urls": ["u"]})})) == (
        "ok",
        False,
    )
    assert await submitted(store, "s2") is None
    found = await submitted(store, "s1")
    assert found is not None and found.output == {"urls": ["u"]}


async def test_a_later_valid_submission_replaces_the_earlier_one(store: Store) -> None:
    await call(store, "s1", {"payload": payload(REPORT, {"urls": ["a"]})})
    await call(store, "s1", {"payload": payload(REPORT, {"urls": [2]})})
    await call(store, "s1", {"payload": payload(REPORT, {"urls": ["b"]})})
    found = await submitted(store, "s1")
    assert found is not None and found.output == {"urls": ["b"]}


def test_stdio_subprocess_serves_initialize_list_and_call() -> None:
    """The real entrypoint over pipes: `python -m ... SESSION` with a file store."""
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite+aiosqlite:///{Path(tmp) / 'probe.sqlite'}"

        async def seed() -> None:
            seeded = Store.from_url(url)
            await seeded.create_all()
            await seeded.start_session("s1", "codex", "m", "/w", "fetch")
            await seeded.save_output_schema("s1", submission_schema(OUTPUT))
            await seeded.dispose()

        asyncio.run(seed())
        requests = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18"},
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "submit",
                    "arguments": {"payload": payload(REPORT, {"urls": ["u"]})},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "submit",
                    "arguments": {"payload": payload(REPORT, {"urls": [9]})},
                },
            },
            {"jsonrpc": "2.0", "id": 5, "method": "ping"},
            "not json",
            "",
            {"jsonrpc": "2.0", "id": 6, "method": "unknown/method"},
        ]
        script = "\n".join(line if isinstance(line, str) else json.dumps(line) for line in requests)
        env = {**os.environ, "AF_STORE__URL": url}
        proc = subprocess.run(
            [sys.executable, "-m", "agentic_factory.job.coders.codex.submission", "s1"],
            input=script + "\n",
            capture_output=True,
            text=True,
            timeout=120,
            env=env,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
        by_id = {line["id"]: line for line in lines if "id" in line and line["id"] is not None}
        assert by_id[1]["result"]["protocolVersion"] == "2025-06-18"
        (tool,) = by_id[2]["result"]["tools"]
        assert tool["name"] == "submit"
        assert by_id[3]["result"] == {
            "content": [{"type": "text", "text": "ok"}],
            "isError": False,
        }
        assert by_id[4]["result"]["isError"] is True
        assert by_id[4]["result"]["content"][0]["text"].startswith("invalid:")
        assert by_id[5]["result"] == {}
        assert by_id[6]["error"]["code"] == -32601
        assert any(line.get("id") is None and "error" in line for line in lines)  # parse error
        assert sum(1 for line in lines if line.get("id") == 2) == 1  # no answer to notif
        assert "asyncpg" not in proc.stderr and "5432" not in proc.stderr  # no credentials

        async def read() -> None:
            checking = Store.from_url(url)
            try:
                found = await submitted(checking, "s1")
                assert found is not None and found.output == {"urls": ["u"]}
            finally:
                await checking.dispose()

        asyncio.run(read())


def test_stdio_subprocess_needs_a_session() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "agentic_factory.job.coders.codex.submission"],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 2
    assert "SESSION" in proc.stderr
