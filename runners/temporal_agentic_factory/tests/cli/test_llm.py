import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentic_factory.callback import Callback
from agentic_factory.step.llm.client import LlmClient
from agentic_factory.step.llm.contract import LlmCall, LlmResult
from agentic_factory.tokens import Tokens
from temporal_agentic_factory.cli import llm as command
from temporal_agentic_factory.cli.app import app

RESULT = LlmResult(text="German", model="sonnet", tokens=Tokens(input=2, output=3), cost_usd=0.01)


def stub_engine(monkeypatch: pytest.MonkeyPatch, result: LlmResult) -> list[LlmCall]:
    calls: list[LlmCall] = []

    async def fake_run(call: LlmCall, callback: Callback, client: LlmClient) -> LlmResult:
        calls.append(call)
        return result

    monkeypatch.setattr(command.engine, "run", fake_run)
    return calls


def test_af_llm_prints_the_answer_and_bills_on_stderr(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = stub_engine(monkeypatch, RESULT)

    result = CliRunner().invoke(app, ["llm", "Which language?", "--provider", "opencode"])

    assert result.exit_code == 0, result.output
    assert result.stdout == "German\n"
    assert "sonnet: 2 in, 3 out" in result.stderr and "$0.0100" in result.stderr
    (call,) = calls
    assert call.prompt == "Which language?" and call.provider == "opencode" and call.model == ""


def test_af_llm_with_a_schema_prints_the_object(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls = stub_engine(monkeypatch, RESULT.model_copy(update={"output": {"language": "German"}}))
    schema = tmp_path / "schema.json"
    schema.write_text(json.dumps({"type": "object"}))

    result = CliRunner().invoke(
        app, ["llm", "-", "--schema", str(schema), "--system", "Be brief."], input="Which?\n"
    )

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {"language": "German"}
    (call,) = calls
    assert call.prompt == "Which?\n" and call.output_schema == {"type": "object"}
    assert call.system_prompt == "Be brief."


def test_af_llm_json_prints_the_whole_result(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_engine(monkeypatch, RESULT)
    result = CliRunner().invoke(app, ["llm", "?", "--json"])
    assert result.exit_code == 0 and json.loads(result.stdout)["text"] == "German"


def test_af_llm_refuses_an_empty_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_engine(monkeypatch, RESULT)
    result = CliRunner().invoke(app, ["llm", "-"], input="  \n")
    assert result.exit_code == 2 and "empty prompt" in result.output
