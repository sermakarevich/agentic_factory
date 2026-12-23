"""Stdio JSON-RPC bridge between the factory engine and `codex app-server`.

The engine cannot speak the app-server protocol itself, so it spawns this
program instead, one run per command, and reads plain JSON lines on stdout:

- `bridge create` starts a thread in the inherited cwd and prints its UUID.
  `thread/inject_items` carries one neutral developer message: without it the
  thread leaves no rollout behind and a later resume finds nothing.
- `bridge compact SESSION` resumes the thread and compacts it, waiting for
  the terminal compaction turn.
- `bridge run [--submit] -- SESSION MODEL PROMPT` resumes the thread and
  starts one turn with the prompt, mirroring every JSON-RPC notification to
  stdout unchanged until the matching `turn/completed` arrives. A resume
  can replay usage from a previous turn, which is filtered by turn ID.

With `--submit` the resume also registers the `factory` MCP server (`python
-m agentic_factory.job.coders.codex.submission SESSION`), whose per-tool
`submit` approval is `approve`: headless runs approve nothing else, and the
server needs that explicit opt-in even with `approvalPolicy: never`.

A missing executable or thread is reported as a recognizable JSON
notification on stdout, `{"method": "factory/error", "params": {"kind":
"coder_not_found" | "session_not_found", "message": ...}}`, so the harness
can raise its typed failure. Typed turn errors are the harness's job: this
program only mirrors them and exits once the matching `turn/completed` (of
any status) arrives.

Process groups belong to the parent engine: the `codex` child is spawned
without `start_new_session`, so it stays in our group and the engine's kill
reaches it too. The child is still closed and reaped on every path.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from importlib.metadata import PackageNotFoundError, version
from itertools import chain
from pathlib import Path
from typing import Any

from agentic_factory.job.coders.codex.rpc import Channel, RpcError

EXECUTABLE = "codex"
APP_SERVER_ARGS = ["app-server", "--stdio"]
SANDBOX = "workspace-write"  # thread-level sandbox name
APPROVAL_POLICY = "never"  # headless: approve nothing, ask nobody


def _sandbox_policy() -> dict[str, Any]:
    """The turn's sandbox policy: workspace-write, plus the ask_human store
    directory as a writable root, so the sandboxed shell can run the external
    `ask_human ask` CLI (it must write its SQLite store there; executing the
    binary itself needs no root). The directory follows the ask_human
    defaults: ASK_HUMAN_DB's parent, else ASK_HUMAN_HOME, else ~/.ask_human."""
    db = os.environ.get("ASK_HUMAN_DB", "").strip()
    if db:
        root = str(Path(db).expanduser().parent)
    else:
        home = os.environ.get("ASK_HUMAN_HOME", "").strip() or str(Path.home() / ".ask_human")
        root = str(Path(home).expanduser())
    return {"type": "workspaceWrite", "networkAccess": False, "writableRoots": [root]}


DEVELOPER_MESSAGE = "Factory session initialized."  # neutral seed; persistence needs one
ERROR_METHOD = "factory/error"
CODER_NOT_FOUND = "coder_not_found"
SESSION_NOT_FOUND = "session_not_found"
SUBMISSION_MODULE = "agentic_factory.job.coders.codex.submission"
STORE_ENV_PREFIX = "AF_STORE__"  # scoped passthrough: the store URL, nothing else

try:
    BRIDGE_VERSION = version("agentic-factory")
except PackageNotFoundError:
    BRIDGE_VERSION = "0.0.0"


def main(argv: list[str] | None = None) -> int:
    """The `python -m ...bridge ...` entrypoint. Returns the exit code."""
    args = _parse(argv if argv is not None else sys.argv[1:])
    if args.command == "create":
        return _create()
    if args.command == "compact":
        return _compact(args.session)
    return _run(args.session, args.model, args.prompt, args.submit)


def _parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="bridge", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("create", help="start a thread here and print its UUID")
    compact = sub.add_parser("compact", help="compact a thread and wait for it")
    compact.add_argument("session", help="thread id to compact")
    run = sub.add_parser("run", help="run one turn and mirror its notifications")
    run.add_argument("--submit", action="store_true", help="enable the factory submit tool")
    run.add_argument("session", help="thread id to resume")
    run.add_argument("model", help="model override; empty keeps the thread's")
    run.add_argument("prompt", help="user input for the turn")
    return parser.parse_args(argv)


def _spawn() -> subprocess.Popen[str]:
    """The app-server child: same process group as us (no `start_new_session`),
    stderr inherited, stdio piped. Raises `FileNotFoundError` when codex is
    not installed."""
    return subprocess.Popen(
        [EXECUTABLE, *APP_SERVER_ARGS],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=None,
        text=True,
        bufsize=1,
    )


def _report(kind: str, message: str) -> None:
    """A recognizable JSON notification on stdout: the harness raises the
    typed failure for it."""
    print(
        json.dumps({"method": ERROR_METHOD, "params": {"kind": kind, "message": message}}),
        flush=True,
    )


def _handshake(channel: Channel) -> None:
    channel.call(
        "initialize", {"clientInfo": {"name": "agentic-factory-bridge", "version": BRIDGE_VERSION}}
    )
    channel.notify("initialized", {})


def _create() -> int:
    try:
        proc = _spawn()
    except FileNotFoundError:
        _report(CODER_NOT_FOUND, f"{EXECUTABLE} is not installed")
        return 1
    channel = Channel(proc)
    try:
        try:
            _handshake(channel)
            started = channel.call(
                "thread/start",
                {
                    "cwd": os.getcwd(),
                    "ephemeral": False,
                    "approvalPolicy": APPROVAL_POLICY,
                    "sandbox": SANDBOX,
                },
            )
            thread_id = started["thread"]["id"]
            channel.call(
                "thread/inject_items",
                {
                    "threadId": thread_id,
                    "items": [
                        {
                            "type": "message",
                            "role": "developer",
                            "content": [{"type": "input_text", "text": DEVELOPER_MESSAGE}],
                        }
                    ],
                },
            )
        except (RpcError, EOFError, KeyError, TypeError) as error:
            print(f"bridge: create failed: {error}", file=sys.stderr, flush=True)
            return 1
        print(thread_id, flush=True)
        return 0
    finally:
        channel.close()


def _resume_params(session: str, model: str, submit: bool) -> dict[str, Any]:
    params: dict[str, Any] = {
        "threadId": session,
        "cwd": os.getcwd(),
        "approvalPolicy": APPROVAL_POLICY,
        "sandbox": SANDBOX,
    }
    if model:
        params["model"] = model
    if submit:
        params["config"] = _mcp_config(session)
    return params


def _mcp_config(session: str) -> dict[str, Any]:
    """The `thread/resume` config override registering the `factory` MCP
    server for one session. The per-tool `submit` approval is `approve`, which
    the server requires even with `approvalPolicy: never`; the server's env is
    only the scoped store passthrough, so no other secret leaks across."""
    return {
        "mcp_servers": {
            "factory": {
                "command": sys.executable,
                "args": ["-m", SUBMISSION_MODULE, session],
                "env": {
                    key: value
                    for key, value in os.environ.items()
                    if key.startswith(STORE_ENV_PREFIX)
                },
                "tools": {"submit": {"approval_mode": "approve"}},
            }
        }
    }


def _compact(session: str) -> int:
    try:
        proc = _spawn()
    except FileNotFoundError:
        _report(CODER_NOT_FOUND, f"{EXECUTABLE} is not installed")
        return 1
    channel = Channel(proc)
    try:
        try:
            _handshake(channel)
            channel.call("thread/resume", _resume_params(session, "", False))
        except RpcError as error:
            _report(SESSION_NOT_FOUND, f"cannot resume thread {session}: {error}")
            return 1
        except EOFError as error:
            print(f"bridge: compact failed: {error}", file=sys.stderr, flush=True)
            return 1
        return _mirror_until_compacted(channel, session)
    finally:
        channel.close()


def _mirror_until_compacted(channel: Channel, session: str) -> int:
    """Wait for both the compaction acknowledgement and its terminal turn."""
    ack = channel.request("thread/compact/start", {"threadId": session})
    acknowledged = False
    terminal: dict[str, Any] | None = None
    try:
        for raw, message in _messages(channel, ack):
            if message.get("id") == ack:
                if "error" in message:
                    _failed(f"compaction rejected: {message['error']}")
                    return 1
                acknowledged = True
            else:
                params = message.get("params")
                if not isinstance(params, dict) or params.get("threadId", session) != session:
                    continue
                print(raw, flush=True)
                if message.get("method") == "turn/completed":
                    turn = params.get("turn")
                    if isinstance(turn, dict):
                        terminal = turn
            if acknowledged and terminal is not None:
                if terminal.get("status") == "completed":
                    return 0
                _failed(f"compaction failed: {terminal.get('error') or terminal.get('status')}")
                return 1
    except EOFError:
        _failed("app-server ended before compaction finished")
    return 1


def _run(session: str, model: str, prompt: str, submit: bool) -> int:
    try:
        proc = _spawn()
    except FileNotFoundError:
        _report(CODER_NOT_FOUND, f"{EXECUTABLE} is not installed")
        return 1
    channel = Channel(proc)
    try:
        try:
            _handshake(channel)
            resumed = channel.call("thread/resume", _resume_params(session, model, submit))
        except RpcError as error:
            _report(SESSION_NOT_FOUND, f"cannot resume thread {session}: {error}")
            return 1
        except EOFError as error:
            _failed(f"run failed: {error}")
            return 1
        thread = resumed.get("thread") if isinstance(resumed, dict) else None
        if not isinstance(thread, dict) or thread.get("id") != session:
            _failed(f"app-server did not resume thread {session}")
            return 1
        return _pump_turn(channel, session, model, prompt)
    finally:
        channel.close()


def _failed(text: str) -> None:
    print(f"bridge: {text}", file=sys.stderr, flush=True)


def _pump_turn(channel: Channel, session: str, model: str, prompt: str) -> int:
    """Start the turn and mirror notifications unchanged, including those
    received while waiting for the `turn/start` ack, until the matching
    `turn/completed` arrives (of any status: typed turn errors are the
    harness's job, from the mirrored lines)."""
    params: dict[str, Any] = {
        "threadId": session,
        "input": [{"type": "text", "text": prompt}],
        "sandboxPolicy": _sandbox_policy(),
        "approvalPolicy": APPROVAL_POLICY,
    }
    if model:
        params["model"] = model
    ack = channel.request("turn/start", params)
    pending: list[tuple[str, dict[str, Any]]] = []
    try:
        for raw, message in _messages(channel, ack):
            if message.get("id") == ack:
                turn_id = _turn_of_ack(raw, message)
                if turn_id is None:
                    return 1
                return _mirror_turn(channel, session, turn_id, pending)
            pending.append((raw, message))
    except EOFError:
        _failed("app-server ended before turn/completed")
        return 1
    return 1


def _mirror_turn(
    channel: Channel, session: str, turn_id: str, pending: list[tuple[str, dict[str, Any]]]
) -> int:
    for raw, message in chain(pending, _messages(channel)):
        params = message.get("params")
        if not isinstance(params, dict) or params.get("threadId", session) != session:
            continue
        reported_turn = _notification_turn(params)
        if reported_turn is not None and reported_turn != turn_id:
            continue
        print(raw, flush=True)
        if message.get("method") == "turn/completed" and reported_turn == turn_id:
            return 0
    return 1


def _notification_turn(params: dict[str, Any]) -> str | None:
    turn = params.get("turn")
    turn_id = turn.get("id") if isinstance(turn, dict) else params.get("turnId")
    return turn_id if isinstance(turn_id, str) else None


def _messages(channel: Channel, ack: int | None = None) -> Iterator[tuple[str, dict[str, Any]]]:
    """Read notifications and the matching response when a request is pending."""
    while True:
        raw = channel.read_raw()
        if raw is None:
            raise EOFError("app-server ended")
        try:
            message = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(message, dict):
            continue
        if "method" in message:
            if "id" in message:
                channel.reject_request(message["id"])
            else:
                yield raw, message
        elif ack is not None and message.get("id") == ack:
            yield raw, message


def _turn_of_ack(raw: str, message: dict[str, Any]) -> str | None:
    """The turn id of a `turn/start` ack; None (after printing the raw answer
    for the harness) on an error answer or a bad shape."""
    if "error" in message:
        print(raw, flush=True)  # the harness reads the typed turn error
        return None
    try:
        turn_id = message["result"]["turn"]["id"]
    except (KeyError, TypeError) as error:
        _failed(f"bad turn/start answer: {error}")
        return None
    if not isinstance(turn_id, str):
        _failed(f"bad turn/start answer: {turn_id!r}")
        return None
    return turn_id


if __name__ == "__main__":
    sys.exit(main())
