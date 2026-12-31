import stat
import sys
from pathlib import Path

import pytest

from agentic_factory.job.coders.pi.bridge import main

FAKE_PI = """import json
import os
import sys

argv_file = os.environ.get("FAKE_PI_ARGV_FILE")
if argv_file:
    with open(argv_file, "w") as f:
        f.write(" ".join(sys.argv[1:]))
for line in sys.stdin:
    command = json.loads(line)
    if command.get("type") != "compact":
        continue
    print(json.dumps({"type": "compaction_start", "reason": "manual"}), flush=True)
    print(
        json.dumps(
            {
                "type": "compaction_end",
                "reason": "manual",
                "result": {"summary": "...", "tokensBefore": 150000},
                "aborted": False,
                "willRetry": False,
            }
        ),
        flush=True,
    )
    print(
        json.dumps(
            {
                "id": command.get("id"),
                "type": "response",
                "command": "compact",
                "success": SUCCESS,
                "error": ERROR,
            }
        ),
        flush=True,
    )
"""


def fake_pi(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, success: bool) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script = bin_dir / "pi"
    error = "" if success else "Nothing to compact (session too small)"
    script.write_text(
        "#!"
        + sys.executable
        + "\n"
        + FAKE_PI.replace("SUCCESS", str(success)).replace("ERROR", repr(error))
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    argv_file = tmp_path / "argv.txt"
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    monkeypatch.setenv("FAKE_PI_ARGV_FILE", str(argv_file))
    return argv_file


def test_compact_succeeds_and_names_the_session_and_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    argv_file = fake_pi(tmp_path, monkeypatch, success=True)
    assert main(["compact", "s1", "opencode-go/muse-ember-1.1"]) == 0
    assert argv_file.read_text() == "--mode rpc --session-id s1 --model opencode-go/muse-ember-1.1"


def test_a_refused_compaction_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_pi(tmp_path, monkeypatch, success=False)
    assert main(["compact", "s1", ""]) == 1


def test_a_missing_pi_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert main(["compact", "s1", ""]) == 1
