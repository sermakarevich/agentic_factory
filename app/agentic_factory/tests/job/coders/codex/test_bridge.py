"""The codex bridge against a fake process or executable: no live inference."""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

import pytest

from agentic_factory.job.coders.codex import bridge

SESSION = "01a244e2-8d83-7c71-b570-58f561247095"
TURN = "turn-1"


class FakeStdin:
    """Records what the bridge writes; closes like a pipe."""

    def __init__(self) -> None:
        self.writes: list[str] = []
        self.closed = False

    def write(self, text: str) -> None:
        self.writes.append(text)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


class FakeStdout:
    """Replays scripted output lines, then EOF."""

    def __init__(self, lines: list[str]) -> None:
        self._lines = [line + "\n" for line in lines]

    def readline(self) -> str:
        if not self._lines:
            return ""
        return self._lines.pop(0)


class FakeProc:
    """A `Popen`-like child the bridge can talk to and reap."""

    def __init__(self, lines: list[str]) -> None:
        self.stdin = FakeStdin()
        self.stdout = FakeStdout(lines)
        self.returncode: int | None = None
        self.terminated = False
        self.killed = False

    def wait(self, timeout: float | None = None) -> int:
        self.returncode = 0
        return 0

    def terminate(self) -> None:
        self.terminated = True

    def kill(self) -> None:
        self.killed = True


def response(message_id: int, result: Any) -> str:
    return json.dumps({"id": message_id, "result": result})


def error_response(message_id: int, text: str) -> str:
    return json.dumps({"id": message_id, "error": {"code": -32600, "message": text}})


def notification(method: str, params: Any) -> str:
    return json.dumps({"method": method, "params": params})


def install(proc: FakeProc, monkeypatch: pytest.MonkeyPatch) -> FakeProc:
    """The bridge spawns this fake instead of a real `codex`."""
    monkeypatch.setattr(bridge, "_spawn", lambda: proc)
    return proc


def written(proc: FakeProc) -> list[dict[str, Any]]:
    return [json.loads(line) for line in proc.stdin.writes]


def test_create_starts_thread_injects_and_prints_uuid(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    proc = install(
        FakeProc(
            [
                response(1, {}),
                response(2, {"thread": {"id": SESSION}}),
                response(3, {}),
            ]
        ),
        monkeypatch,
    )
    assert bridge.main(["create"]) == 0
    out = capsys.readouterr().out
    assert out.strip() == SESSION
    calls = written(proc)
    assert calls[0]["method"] == "initialize"
    assert calls[1] == {"method": "initialized", "params": {}}
    assert calls[2] == {
        "id": 2,
        "method": "thread/start",
        "params": {
            "cwd": os.getcwd(),
            "ephemeral": False,
            "approvalPolicy": "never",
            "sandbox": "workspace-write",
        },
    }
    assert calls[3]["method"] == "thread/inject_items"
    assert calls[3]["params"]["threadId"] == SESSION
    (item,) = calls[3]["params"]["items"]
    assert item["role"] == "developer"
    assert proc.stdin.closed  # reaped on the happy path too


def test_create_reports_missing_executable(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(bridge, "EXECUTABLE", "definitely-not-a-codex-binary")
    assert bridge.main(["create"]) == 1
    out = capsys.readouterr().out
    assert json.loads(out) == {
        "method": "factory/error",
        "params": {
            "kind": "coder_not_found",
            "message": "definitely-not-a-codex-binary is not installed",
        },
    }


def test_run_mirrors_only_matching_notifications_including_before_ack(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("ASK_HUMAN_DB", raising=False)
    monkeypatch.delenv("ASK_HUMAN_HOME", raising=False)
    early = notification("item/started", {"threadId": SESSION})
    historical = notification(
        "thread/tokenUsage/updated", {"threadId": SESSION, "turnId": "previous-turn"}
    )
    other = notification(
        "turn/completed", {"threadId": SESSION, "turn": {"id": "turn-9", "status": "completed"}}
    )
    matching = notification(
        "turn/completed",
        {"threadId": SESSION, "turn": {"id": TURN, "status": "failed", "error": {"x": 1}}},
    )
    proc = install(
        FakeProc(
            [
                response(1, {}),
                response(2, {"thread": {"id": SESSION}}),
                historical,
                early,
                response(3, {"turn": {"id": TURN}}),
                other,
                matching,
            ]
        ),
        monkeypatch,
    )
    assert bridge.main(["run", "--", SESSION, "", "do the thing"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [early, matching]
    calls = written(proc)
    assert calls[2]["method"] == "thread/resume"
    assert calls[2]["params"] == {
        "threadId": SESSION,
        "cwd": os.getcwd(),
        "approvalPolicy": "never",
        "sandbox": "workspace-write",
    }
    assert calls[3]["method"] == "turn/start"
    assert calls[3]["params"]["input"] == [{"type": "text", "text": "do the thing"}]
    assert calls[3]["params"]["sandboxPolicy"] == {
        "type": "workspaceWrite",
        "networkAccess": False,
        "writableRoots": [str(Path.home() / ".ask_human")],
    }
    assert calls[3]["params"]["approvalPolicy"] == "never"
    assert "model" not in calls[3]["params"]  # empty keeps the thread's


def test_sandbox_policy_writable_root_follows_ask_human_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ASK_HUMAN_DB", "/tmp/somewhere/q.db")
    assert bridge._sandbox_policy()["writableRoots"] == ["/tmp/somewhere"]
    monkeypatch.delenv("ASK_HUMAN_DB")
    monkeypatch.setenv("ASK_HUMAN_HOME", "~/elsewhere")
    assert bridge._sandbox_policy()["writableRoots"] == [str(Path.home() / "elsewhere")]


def test_run_applies_nonempty_model(monkeypatch: pytest.MonkeyPatch) -> None:
    proc = install(
        FakeProc(
            [
                response(1, {}),
                response(2, {"thread": {"id": SESSION}}),
                response(3, {"turn": {"id": TURN}}),
                notification(
                    "turn/completed", {"threadId": SESSION, "turn": {"id": TURN, "status": "ok"}}
                ),
            ]
        ),
        monkeypatch,
    )
    assert bridge.main(["run", "--", SESSION, "gpt-5", "hi"]) == 0
    calls = written(proc)
    assert calls[2]["params"]["model"] == "gpt-5"
    assert calls[3]["params"]["model"] == "gpt-5"


def test_run_submit_registers_factory_mcp_with_scoped_env(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("AF_STORE__URL", "sqlite+aiosqlite:///factory.sqlite")
    monkeypatch.setenv("SOME_SECRET", "keep-me-out")
    proc = install(
        FakeProc(
            [
                response(1, {}),
                response(2, {"thread": {"id": SESSION}}),
                response(3, {"turn": {"id": TURN}}),
                notification(
                    "turn/completed", {"threadId": SESSION, "turn": {"id": TURN, "status": "ok"}}
                ),
            ]
        ),
        monkeypatch,
    )
    assert bridge.main(["run", "--submit", "--", SESSION, "", "hi"]) == 0
    capsys.readouterr()
    (resume,) = [call for call in written(proc) if call.get("method") == "thread/resume"]
    factory = resume["params"]["config"]["mcp_servers"]["factory"]
    assert factory["command"] == sys.executable
    assert factory["args"] == ["-m", bridge.SUBMISSION_MODULE, SESSION]
    assert factory["env"] == {"AF_STORE__URL": "sqlite+aiosqlite:///factory.sqlite"}
    assert factory["tools"] == {"submit": {"approval_mode": "approve"}}


def test_run_reports_missing_thread(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    proc = install(FakeProc([response(1, {}), error_response(2, "no rollout found")]), monkeypatch)
    assert bridge.main(["run", "--", "missing-session", "", "hi"]) == 1
    out = capsys.readouterr().out
    assert json.loads(out) == {
        "method": "factory/error",
        "params": {
            "kind": "session_not_found",
            "message": "cannot resume thread missing-session: no rollout found",
        },
    }
    assert [call.get("method") for call in written(proc) if "method" in call] == [
        "initialize",
        "initialized",
        "thread/resume",
    ]  # no turn started


def test_run_completion_before_ack_still_matches(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    completed = notification(
        "turn/completed", {"threadId": SESSION, "turn": {"id": TURN, "status": "completed"}}
    )
    install(
        FakeProc(
            [
                response(1, {}),
                response(2, {"thread": {"id": SESSION}}),
                completed,
                response(3, {"turn": {"id": TURN}}),
            ]
        ),
        monkeypatch,
    )
    assert bridge.main(["run", "--", SESSION, "", "hi"]) == 0
    assert capsys.readouterr().out.splitlines() == [completed]


def test_run_passes_turn_error_ack_to_harness(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ack = error_response(3, "thread is already running a turn")
    install(FakeProc([response(1, {}), response(2, {"thread": {"id": SESSION}}), ack]), monkeypatch)
    assert bridge.main(["run", "--", SESSION, "", "hi"]) == 1
    assert capsys.readouterr().out.splitlines() == [ack]


def test_run_fails_when_server_dies_first(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    install(FakeProc([response(1, {}), response(2, {"thread": {"id": SESSION}})]), monkeypatch)
    assert bridge.main(["run", "--", SESSION, "", "hi"]) == 1
    assert capsys.readouterr().err != ""


def test_compact_resumes_compacts_and_waits(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    started = notification("item/started", {"threadId": SESSION})
    completed = notification(
        "turn/completed", {"threadId": SESSION, "turn": {"id": "cturn", "status": "completed"}}
    )
    proc = install(
        FakeProc(
            [
                response(1, {}),
                response(2, {"thread": {"id": SESSION}}),
                started,
                completed,
                response(3, {}),
            ]
        ),
        monkeypatch,
    )
    assert bridge.main(["compact", SESSION]) == 0
    assert capsys.readouterr().out.splitlines() == [started, completed]
    calls = written(proc)
    assert calls[2]["method"] == "thread/resume"
    assert calls[3] == {"id": 3, "method": "thread/compact/start", "params": {"threadId": SESSION}}


def test_compact_returns_failure_for_an_unsuccessful_terminal_turn(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    completed = notification(
        "turn/completed",
        {"threadId": SESSION, "turn": {"id": "cturn", "status": "failed", "error": "quota"}},
    )
    install(
        FakeProc(
            [response(1, {}), response(2, {"thread": {"id": SESSION}}), response(3, {}), completed]
        ),
        monkeypatch,
    )
    assert bridge.main(["compact", SESSION]) == 1
    assert "compaction failed: quota" in capsys.readouterr().err


def test_compact_reports_missing_thread(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    install(FakeProc([response(1, {}), error_response(2, "no rollout found")]), monkeypatch)
    assert bridge.main(["compact", "missing-session"]) == 1
    assert json.loads(capsys.readouterr().out)["params"]["kind"] == "session_not_found"


STUB = """\
import json
import sys


def main():
    for line in sys.stdin:
        message = json.loads(line)
        if "id" not in message:
            continue  # initialized notification
        method = message["method"]
        answer = None
        if method == "initialize":
            answer = {"id": message["id"], "result": {}}
        elif method == "thread/start":
            answer = {"id": message["id"], "result": {"thread": {"id": "thread-stub-1"}}}
        elif method == "thread/inject_items":
            answer = {"id": message["id"], "result": {}}
        elif method == "thread/resume":
            answer = {
                "id": message["id"],
                "result": {"thread": {"id": message["params"]["threadId"]}},
            }
        elif method == "thread/compact/start":
            thread_id = message["params"]["threadId"]
            print(json.dumps({"id": message["id"], "result": {}}), flush=True)
            print(
                json.dumps(
                    {
                        "method": "turn/completed",
                        "params": {
                            "threadId": thread_id,
                            "turn": {"id": "c", "status": "completed"},
                        },
                    }
                ),
                flush=True,
            )
            continue
        elif method == "turn/start":
            thread_id = message["params"]["threadId"]
            print(
                json.dumps({"id": message["id"], "result": {"turn": {"id": "t"}}}), flush=True
            )
            print(
                json.dumps(
                    {
                        "method": "turn/completed",
                        "params": {"threadId": thread_id, "turn": {"id": "t", "status": "ok"}},
                    }
                ),
                flush=True,
            )
            continue
        print(json.dumps(answer), flush=True)


main()
"""


def _stub_codex(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    script = tmp_path / "codex"
    script.write_text(f"#!{sys.executable}\n" + STUB)
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.chdir(tmp_path)


def test_end_to_end_against_fake_executable(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The real spawn path (same process group, reap on exit) with a stub `codex`."""
    _stub_codex(tmp_path, monkeypatch)
    assert bridge.main(["create"]) == 0
    assert capsys.readouterr().out.strip() == "thread-stub-1"
    assert bridge.main(["compact", "thread-stub-1"]) == 0
    capsys.readouterr()
    assert bridge.main(["run", "--", "thread-stub-1", "", "hello"]) == 0
    mirrored = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert mirrored == [
        {
            "method": "turn/completed",
            "params": {"threadId": "thread-stub-1", "turn": {"id": "t", "status": "ok"}},
        }
    ]
    assert bridge.main(["run", "--submit", "--", "thread-stub-1", "", "hello"]) == 0
