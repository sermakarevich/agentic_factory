import json
from pathlib import Path
from typing import Any

import pytest

from agentic_factory.failure import BadOutput, ProviderError
from agentic_factory.settings.load import settings
from agentic_factory.step.llm import claude
from agentic_factory.step.llm.claude import ClaudeLlm
from agentic_factory.step.llm.contract import LlmCall
from agentic_factory.tokens import Tokens

SCHEMA = {"type": "object", "properties": {"language": {"type": "string"}}}

RESULT: dict[str, Any] = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "num_turns": 1,
    "result": "German",
    "session_id": "abc",
    "usage": {
        "input_tokens": 2,
        "output_tokens": 3,
        "cache_read_input_tokens": 100,
        "cache_creation_input_tokens": 3353,
    },
    "total_cost_usd": 0.0134,
}


def test_a_plain_call_is_one_request_with_no_tools_and_our_system_prompt() -> None:
    argv = ClaudeLlm().command(LlmCall(prompt="Which language?", model="sonnet"))

    assert argv[:3] == ["claude", "-p", "Which language?"]
    assert argv[argv.index("--tools") + 1] == ""
    assert argv[argv.index("--max-turns") + 1] == "1"
    assert "--strict-mcp-config" in argv
    assert argv[argv.index("--output-format") + 1] == "json"
    assert argv[argv.index("--model") + 1] == "sonnet"
    assert argv[argv.index("--system-prompt") + 1] == settings.step.llm.system_prompt
    assert "--json-schema" not in argv


def test_a_schema_call_gets_the_schema_and_the_turn_it_takes_to_emit_the_object() -> None:
    call = LlmCall(prompt="?", model="sonnet", system_prompt="Be brief.", output_schema=SCHEMA)
    argv = ClaudeLlm().command(call)

    assert argv[argv.index("--max-turns") + 1] == str(settings.step.llm.claude.schema_turns)
    assert json.loads(argv[argv.index("--json-schema") + 1]) == SCHEMA
    assert argv[argv.index("--system-prompt") + 1] == "Be brief."


def test_the_result_object_becomes_the_reply() -> None:
    reply = ClaudeLlm().parse(json.dumps(RESULT), LlmCall(prompt="?"))

    assert reply.text == "German" and reply.output is None
    assert reply.tokens == Tokens(input=2, output=3, cache_read=100, cache_write=3353)
    assert reply.cost_usd == 0.0134


def test_the_structured_output_is_the_object() -> None:
    result = {**RESULT, "structured_output": {"language": "German"}}
    call = LlmCall(prompt="?", output_schema=SCHEMA)
    assert ClaudeLlm().parse(json.dumps(result), call).output == {"language": "German"}


def test_a_schema_answered_without_an_object_is_a_bad_output() -> None:
    call = LlmCall(prompt="?", output_schema=SCHEMA)
    with pytest.raises(BadOutput, match="no structured output; claude said: German"):
        ClaudeLlm().parse(json.dumps(RESULT), call)


def test_an_error_result_is_the_providers_failure() -> None:
    result = {**RESULT, "is_error": True, "subtype": "error_during_execution", "result": "no"}
    with pytest.raises(ProviderError, match="claude error_during_execution: no"):
        ClaudeLlm().parse(json.dumps(result), LlmCall(prompt="?"))


def test_anything_but_a_result_object_is_the_providers_failure() -> None:
    with pytest.raises(ProviderError, match="no result object: Not logged in"):
        ClaudeLlm().parse("Not logged in\n", LlmCall(prompt="?"))


async def test_complete_runs_the_command_in_the_workdir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runs: list[tuple[list[str], str, float]] = []

    async def fake_run_once(argv: list[str], workdir: str, timeout_sec: float, env=None) -> str:  # type: ignore[no-untyped-def]
        runs.append((argv, workdir, timeout_sec))
        return json.dumps(RESULT)

    monkeypatch.setattr(claude, "run_once", fake_run_once)
    call = LlmCall(prompt="?", model="sonnet", timeout_sec=7)

    reply = await ClaudeLlm().complete(call, str(tmp_path))

    assert reply.text == "German"
    ((argv, workdir, timeout),) = runs
    assert argv[0] == "claude" and workdir == str(tmp_path) and timeout == 7


def test_the_default_model_is_the_llm_steps_own_setting() -> None:
    assert ClaudeLlm.default_model == settings.step.llm.claude.default_model
