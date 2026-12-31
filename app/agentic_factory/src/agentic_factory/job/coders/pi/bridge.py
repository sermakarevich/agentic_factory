"""RPC compact bridge between the factory engine and `pi --mode rpc`.

The engine cannot speak pi's RPC protocol itself, and `/compact` as a `-p`
prompt compacts nothing — pi sends it to the model as plain text (measured
on pi 1.12.0). So `compact_command` spawns this program instead, as Codex's
bridge does for its app-server: it starts pi in RPC mode on the session,
sends one `compact` command and waits for its response, then closes pi's
stdin for an orderly exit. Exit code 0 means pi compacted; anything else
(missing `pi`, a refused or failed compaction, pi ending early) is 1 with
the reason on stderr. The engine treats compaction as best effort — it
reports the failure as an event and runs the job anyway — so this program
only has to tell the truth about the exit code.

The child runs in the inherited cwd, like every session call: pi scopes
sessions by project directory, so the session must be opened from the
workdir it was created in. Its stderr is inherited, so pi's diagnostics
reach the job log; stdout is the protocol, read line by line until the
compact response arrives (the `compaction_start`/`compaction_end` events
before it are pi's own progress, not ours to use).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys

EXECUTABLE = "pi"
COMPACT_REQUEST_ID = "compact"
SHUTDOWN_WAIT_SEC = 10  # how long pi may take to exit once its stdin closes


def main(argv: list[str] | None = None) -> int:
    """The `python -m ...bridge ...` entrypoint. Returns the exit code."""
    args = _parse(argv if argv is not None else sys.argv[1:])
    return _compact(args.session, args.model)


def _parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="bridge", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    compact = sub.add_parser("compact", help="compact a session and wait for it")
    compact.add_argument("session", help="session id to compact")
    compact.add_argument("model", help="model to summarize with; empty keeps the session's")
    return parser.parse_args(argv)


def _compact(session: str, model: str) -> int:
    try:
        proc = _spawn(session, model)
    except FileNotFoundError:
        print(f"bridge: {EXECUTABLE} is not installed", file=sys.stderr, flush=True)
        return 1
    try:
        return _wait_for_compaction(proc)
    finally:
        _shutdown(proc)


def _spawn(session: str, model: str) -> subprocess.Popen[str]:
    """`pi` in RPC mode on the session, in the inherited cwd. Raises
    `FileNotFoundError` when pi is not installed."""
    argv = [EXECUTABLE, "--mode", "rpc", "--session-id", session]
    if model:
        argv += ["--model", model]
    return subprocess.Popen(
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=None,
        text=True,
        bufsize=1,
    )


def _wait_for_compaction(proc: subprocess.Popen[str]) -> int:
    """Send `compact` and read until its response: 0 when pi compacted, 1
    when it refused or the stream ended first."""
    assert proc.stdin is not None and proc.stdout is not None
    proc.stdin.write(json.dumps({"id": COMPACT_REQUEST_ID, "type": "compact"}) + "\n")
    proc.stdin.flush()
    for line in proc.stdout:
        try:
            message = json.loads(line)
        except ValueError:
            continue  # not a protocol record; pi keeps stdout for those
        if not isinstance(message, dict):
            continue
        if message.get("type") != "response" or message.get("id") != COMPACT_REQUEST_ID:
            continue  # a compaction event, on its way to the same answer
        if message.get("success") is True:
            return 0
        error = message.get("error")
        print(f"bridge: pi compaction failed: {error}", file=sys.stderr, flush=True)
        return 1
    print("bridge: pi ended before compaction finished", file=sys.stderr, flush=True)
    return 1


def _shutdown(proc: subprocess.Popen[str]) -> None:
    """Close pi's stdin (its orderly exit), waiting briefly, then kill."""
    try:
        if proc.stdin is not None:
            proc.stdin.close()
    except (BrokenPipeError, OSError):
        pass
    try:
        proc.wait(timeout=SHUTDOWN_WAIT_SEC)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


if __name__ == "__main__":
    sys.exit(main())
