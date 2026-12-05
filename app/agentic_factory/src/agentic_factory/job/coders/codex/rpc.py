"""Line-delimited JSON-RPC over a child process's stdio.

`codex app-server --stdio` speaks JSON-RPC as text lines: one JSON value per
line, read from its stdout and written to its stdin. This module is only the
plumbing: framing, request ids, and closing the child down. `bridge` decides
which methods to call and what to do with the answers.
"""

from __future__ import annotations

import contextlib
import json
from typing import Any


class RpcError(Exception):
    """The server answered a request with an error object."""

    def __init__(self, code: Any, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class Channel:
    """A JSON-RPC channel to a `Popen`-like child with text `stdin`/`stdout`.

    The child stays in our process group (no `start_new_session` at spawn),
    so the engine that owns the group kills it with us. `close` still reaps
    it on every path: EOF on stdin, a wait, then terminate, then kill.
    """

    def __init__(self, proc: Any) -> None:
        self._proc = proc
        self._next_id = 0

    def notify(self, method: str, params: dict[str, Any]) -> None:
        """A Notification: no id, so the server sends no answer."""
        self._write({"method": method, "params": params})

    def request(self, method: str, params: dict[str, Any]) -> int:
        """A Request: returns its id; the answer arrives in a later `read`."""
        self._next_id += 1
        self._write({"id": self._next_id, "method": method, "params": params})
        return self._next_id

    def reject_request(self, message_id: Any) -> None:
        """Tell the server an unattended client cannot answer its request."""
        self._write({"id": message_id, "error": {"code": -32601, "message": "Unattended client"}})

    def call(self, method: str, params: dict[str, Any]) -> Any:
        """A Request answered before anything else matters: blocks until the
        response with its id arrives, dropping notifications on the floor.
        Raises `RpcError` on an error response, `EOFError` at end of output."""
        wanted = self.request(method, params)
        while True:
            message = self.read()
            if message is None:
                raise EOFError(f"app-server ended while waiting for {method}")
            if "id" in message and "method" in message:
                self.reject_request(message["id"])
                continue
            if message.get("id") == wanted:
                if "error" in message:
                    error = message["error"] or {}
                    raise RpcError(error.get("code"), str(error.get("message", error)))
                return message.get("result")
            # A notification (or someone else's answer): not ours to keep.

    def read(self) -> dict[str, Any] | None:
        """The next output line decoded, or None at end of output. Blank lines
        are skipped; a line that is not a JSON object is returned as `{"text":
        line}` so the caller sees what the server said."""
        while True:
            line = self._proc.stdout.readline()
            if line == "" or line is None:
                return None
            if not line.strip():
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                return {"text": line}
            if isinstance(message, dict):
                return message
            return {"text": line}

    def read_raw(self) -> str | None:
        """The next output line verbatim (no trailing newline), or None at
        end of output. Blank lines are skipped."""
        while True:
            line = self._proc.stdout.readline()
            if line == "" or line is None:
                return None
            text = line if isinstance(line, str) else str(line)
            if not text.strip():
                continue
            return text.rstrip("\n")

    def close(self) -> None:
        """EOF on stdin, then reap: wait, terminate, kill, each bounded, so a
        hung server cannot wedge the bridge. Never raises."""
        proc = self._proc
        try:
            stdin = proc.stdin
            if stdin is not None and not getattr(stdin, "closed", False):
                with contextlib.suppress(BrokenPipeError, ValueError, OSError):
                    stdin.close()
            try:
                proc.wait(timeout=5)
                return
            except Exception:
                pass
            for stop in (proc.terminate, proc.kill):
                try:
                    stop()
                except Exception:
                    break
                try:
                    proc.wait(timeout=5)
                    return
                except Exception:
                    continue
        finally:
            with contextlib.suppress(Exception):
                proc.wait(timeout=1)

    def _write(self, value: dict[str, Any]) -> None:
        stdin = self._proc.stdin
        stdin.write(json.dumps(value) + "\n")
        stdin.flush()
