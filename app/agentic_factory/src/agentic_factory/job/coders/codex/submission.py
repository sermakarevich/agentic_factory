"""A small stdio MCP server exposing one tool, `submit`, bound to one factory session.

Run as `python -m agentic_factory.job.coders.codex.submission SESSION`: the server
reads JSON-RPC messages as lines on stdin and writes answers as lines on stdout.
The bridge registers this program as the `factory` MCP server, so the model sees
the tool as `factory.submit`; headless tool approval is configured on the bridge.

The session comes from argv alone, never from tool arguments: a turn can only
ever submit its own session, and no argument may name another one. The tool takes
one argument, `payload`: the submission object `{"report": ..., "output": ...}`
matching the session's saved schema (a JSON string of the same object is also
accepted). Checking and saving go through the same `submit` the `af output
submit` command uses, so the semantics match: a valid submission is saved,
replacing any earlier one, and answers `ok`; an invalid one saves nothing and
answers with every schema error. Nothing secret ever goes on the wire or into
the logs: answers carry only `ok` or validation text, and failures are logged by
exception type only, never with connection details.
"""

import asyncio
import json
import sys
from importlib.metadata import PackageNotFoundError, version
from typing import Any

from factory_settings.shared import shared
from factory_store.store import Store

from agentic_factory.job.submission import submit as submission

TOOL_NAME = "submit"  # the model sees this as factory.submit through the factory server
SERVER_NAME = "factory"
DEFAULT_PROTOCOL_VERSION = "2025-06-18"
USAGE = "usage: python -m agentic_factory.job.coders.codex.submission SESSION"

try:
    SERVER_VERSION = version("agentic-factory")
except PackageNotFoundError:
    SERVER_VERSION = "0.0.0"

TOOL: dict[str, Any] = {
    "name": TOOL_NAME,
    "title": "Submit this job's result",
    "description": (
        "Submit this job's result for its bound factory session. payload is the "
        "submission object {report: {task, done, not_done, problems, verdict}, "
        "output?: ...} matching the session's saved schema. A valid submission "
        "replaces any earlier one; an invalid one saves nothing and reports "
        "every schema error."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "payload": {
                "type": "object",
                "description": (
                    "The submission: the coder's report, plus the job's output "
                    "when the job asks for one."
                ),
                "properties": {
                    "report": {
                        "type": "object",
                        "description": "What was done: task, done, not_done, problems, verdict.",
                    },
                    "output": {
                        "description": "The job's output, matching the session's output schema."
                    },
                },
                "required": ["report"],
            }
        },
        "required": ["payload"],
        "additionalProperties": False,
    },
}

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603


def _answer(result: Any, message_id: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "result": result}


def _failure(code: int, text: str, message_id: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "error": {"code": code, "message": text}}


def _tool_result(text: str, failed: bool) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": failed}


def _log(text: str) -> None:
    """One stderr line. Callers pass static text and type names only: never a
    URL, an argument, or anything that could carry a credential."""
    print(f"factory-submit: {text}", file=sys.stderr, flush=True)


def _static_answer(method: str, message_id: Any) -> dict[str, Any] | None:
    """The answer for a method needing no I/O, or None when it needs more."""
    match method:
        case "ping":
            result: Any = {}
        case "tools/list":
            result = {"tools": [TOOL]}
        case "resources/list":
            result = {"resources": []}
        case "resources/templates/list":
            result = {"resourceTemplates": []}
        case "prompts/list":
            result = {"prompts": []}
        case _:
            return None
    return _answer(result, message_id)


async def dispatch(store: Store, session_id: str, message: Any) -> dict[str, Any] | None:
    """The answer to one decoded JSON-RPC message, or None for notifications
    (JSON-RPC answers only requests; MCP's `notifications/*` carry no id)."""
    if not isinstance(message, dict):
        return _failure(INVALID_REQUEST, "invalid request: not an object", None)
    message_id = message.get("id")
    method = message.get("method")
    if message_id is None or not isinstance(method, str):
        if message_id is None:
            return None  # every notification is acknowledged by silence
        return _failure(INVALID_REQUEST, "invalid request: no method", message_id)
    if method == "initialize":
        return _initialized(message, message_id)
    if method == "tools/call":
        return await _call(store, session_id, message, message_id)
    return _static_answer(method, message_id) or _failure(
        METHOD_NOT_FOUND, f"method not found: {method}", message_id
    )


def _initialized(message: dict[str, Any], message_id: Any) -> dict[str, Any]:
    """The MCP handshake: echo the client's protocol version, offer only tools."""
    params = message.get("params")
    protocol = DEFAULT_PROTOCOL_VERSION
    if isinstance(params, dict) and isinstance(params.get("protocolVersion"), str):
        protocol = params["protocolVersion"]
    return _answer(
        {
            "protocolVersion": protocol,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        },
        message_id,
    )


class _BadPayload(ValueError):
    """A tool argument the model can fix: missing, misshapen, or unparsable."""


def _coerce_payload(arguments: dict[str, Any]) -> dict[str, Any]:
    """The submission object from the tool arguments. Accepts the object itself
    or its JSON string; rejects anything else, including extra arguments, so no
    call can smuggle in another session."""
    extra = sorted(key for key in arguments if key != "payload")
    if extra:
        names = ", ".join(repr(key) for key in extra)
        raise _BadPayload(
            f"unknown argument(s) {names}: this tool takes only 'payload', "
            "and always submits its bound session"
        )
    if "payload" not in arguments:
        raise _BadPayload(
            "missing required argument 'payload': the submission object "
            "{report: {task, done, not_done, problems, verdict}, output?: ...}"
        )
    payload = arguments["payload"]
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError as error:
            raise _BadPayload(
                "payload is not valid JSON: "
                f"{error.msg} at line {error.lineno} column {error.colno}"
            ) from None
    if not isinstance(payload, dict):
        raise _BadPayload("invalid payload: the submission must be a JSON object")
    return payload


async def _submit_text(store: Store, session_id: str, text: str) -> str | None:
    """Save the submission text for the session; None when saved, else the
    error text for the model. Only a valid submission is ever persisted."""
    try:
        checked = await submission.submit(store, session_id, text)
    except submission.NoSchemaSaved:
        return f"no submission schema is saved for session {session_id}"
    except Exception as error:  # never leak store details (e.g. the DB url) to the model
        _log(f"tools/call failed: {type(error).__name__}")
        return "internal error: the submission was not saved"
    if checked.errors:
        return "\n".join(["invalid:", *checked.errors])
    return None


async def _call(
    store: Store, session_id: str, message: dict[str, Any], message_id: Any
) -> dict[str, Any]:
    """Run `submit` for the bound session and report `ok` or every error."""
    params = message.get("params")
    if not isinstance(params, dict):
        return _failure(INVALID_PARAMS, "invalid params: params must be an object", message_id)
    if params.get("name") != TOOL_NAME:
        return _failure(INVALID_PARAMS, f"unknown tool {params.get('name')!r}", message_id)
    arguments = params.get("arguments", {})
    if not isinstance(arguments, dict):
        return _failure(INVALID_PARAMS, "invalid params: arguments must be an object", message_id)
    try:
        payload = _coerce_payload(arguments)
    except _BadPayload as error:
        return _answer(_tool_result(str(error), True), message_id)
    failure = await _submit_text(store, session_id, json.dumps(payload))
    if failure is not None:
        return _answer(_tool_result(failure, True), message_id)
    return _answer(_tool_result("ok", False), message_id)


def make_store() -> Store:
    """The shared store, where the workflow saved the session's schema."""
    return Store.from_url(shared.store.url)


async def serve(session_id: str, store: Store) -> None:
    """Answer stdin line by line until EOF; malformed lines get a parse error."""
    stdin, stdout = sys.stdin, sys.stdout
    while True:
        line = await asyncio.to_thread(stdin.readline)
        if not line:
            return
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            _write(stdout, _failure(PARSE_ERROR, "parse error: not JSON", None))
            continue
        try:
            answer = await dispatch(store, session_id, message)
        except Exception as error:  # defensive: _call already maps its own failures
            _log(f"dispatch failed: {type(error).__name__}")
            message_id = message.get("id") if isinstance(message, dict) else None
            answer = _failure(INTERNAL_ERROR, "internal error", message_id)
        if answer is not None:
            _write(stdout, answer)


def _write(stdout: Any, answer: dict[str, Any]) -> None:
    stdout.write(json.dumps(answer) + "\n")
    stdout.flush()


async def _run(session_id: str) -> None:
    store = make_store()
    try:
        await serve(session_id, store)
    finally:
        await store.dispose()


def main(argv: list[str]) -> int:
    """The `python -m ... SESSION` entrypoint: one bound session, then serve."""
    if len(argv) != 1 or not argv[0]:
        print(USAGE, file=sys.stderr)
        return 2
    asyncio.run(_run(argv[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
