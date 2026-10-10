import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from agentic_factory.failure import BadOutput, ProviderError
from agentic_factory.job.coders.opencode.harness import OpencodeHarness
from agentic_factory.settings.load import settings
from agentic_factory.step.llm import opencode
from agentic_factory.step.llm.contract import LlmCall
from agentic_factory.step.llm.opencode import OpencodeLlm, output_of, prompt_of, unfenced
from agentic_factory.tokens import Tokens, Usage

SCHEMA = {
    "type": "object",
    "properties": {"language": {"type": "string"}},
    "required": ["language"],
}
SESSION = "ses_1"


def line(type_: str, **part: Any) -> str:
    return json.dumps(
        {"type": type_, "timestamp": 1_791_433_192_692, "sessionID": SESSION, "part": part}
    )


STEP_FINISH = line(
    "step_finish",
    reason="stop",
    cost=0.00005,
    tokens={"input": 260, "output": 11, "cache": {"read": 5, "write": 0}},
)
STREAM_WITH_TOTALS = "\n".join(
    [line("step_start"), line("text", text="Ger"), line("text", text="man"), STEP_FINISH]
)
STREAM_WITHOUT_TOTALS = "\n".join([line("step_start"), line("text", text="German")])

SOON = (
    int(datetime.now(tz=UTC).timestamp() * 1000) + 60_000
)  # a message written after the call started

MESSAGES = {
    "data": [
        {"type": "user", "time": {"created": SOON}},
        {
            "type": "assistant",
            "time": {"created": SOON + 1000},
            "tokens": {"input": 348, "output": 19, "cache": {"read": 0, "write": 0}},
            "cost": 0.0001,
        },
    ]
}


def test_the_command_names_the_agent_and_sends_the_prompt_last() -> None:
    argv = OpencodeLlm().command(LlmCall(prompt="Which language?", model="m/x"))
    assert argv[:5] == ["opencode", "run", "--standalone", "--format", "json"]
    assert argv[argv.index("--agent") + 1] == settings.step.llm.opencode.agent
    assert argv[argv.index("--model") + 1] == "m/x"
    assert argv[-1] == "Which language?"


def test_the_agent_in_the_environment_has_no_tools_and_our_system_prompt() -> None:
    env = OpencodeLlm().environment(LlmCall(prompt="?", system_prompt="Be brief."))
    config = json.loads(env["OPENCODE_CONFIG_CONTENT"])
    agent = config["agent"][settings.step.llm.opencode.agent]
    assert agent["tools"] == {"*": False} and agent["prompt"] == "Be brief."

    env = OpencodeLlm().environment(LlmCall(prompt="?"))
    agent = json.loads(env["OPENCODE_CONFIG_CONTENT"])["agent"][settings.step.llm.opencode.agent]
    assert agent["prompt"] == settings.step.llm.system_prompt


def test_the_schema_goes_into_the_prompt() -> None:
    assert prompt_of(LlmCall(prompt="Which?")) == "Which?"
    text = prompt_of(LlmCall(prompt="Which?", output_schema=SCHEMA))
    assert text.startswith("Which?\n\n") and "no code fence" in text
    assert text.endswith(json.dumps(SCHEMA))


def test_the_stream_gives_the_text_and_the_totals() -> None:
    session_id, text, usage = OpencodeLlm().parse(STREAM_WITH_TOTALS)
    assert session_id == SESSION and text == "German"
    assert usage == Usage(tokens=Tokens(input=260, output=11, cache_read=5), cost_usd=0.00005)


def test_a_stream_without_the_last_line_has_no_totals() -> None:
    session_id, text, usage = OpencodeLlm().parse(STREAM_WITHOUT_TOTALS)
    assert session_id == SESSION and text == "German" and usage is None


def test_an_error_line_is_the_providers_failure() -> None:
    stream = json.dumps({"type": "error", "sessionID": SESSION, "error": {"name": "AuthError"}})
    with pytest.raises(ProviderError, match="AuthError"):
        OpencodeLlm().parse(stream)


def test_an_answer_cut_by_the_length_limit_is_a_bad_output() -> None:
    cut = line("step_finish", reason="length", cost=0.0, tokens={"input": 1, "output": 1})
    with pytest.raises(BadOutput, match="length limit"):
        OpencodeLlm().parse("\n".join([line("text", text="Ger"), cut]))


def test_the_object_is_read_from_the_text_fenced_or_not() -> None:
    assert output_of("German", None) is None
    assert output_of(' {"language": "German"} ', SCHEMA) == {"language": "German"}
    assert output_of('```json\n{"language": "German"}\n```', SCHEMA) == {"language": "German"}
    assert unfenced("```\n{}\n```") == "{}" and unfenced("```json\n{}") == "{}"


def test_a_text_that_is_not_the_object_is_a_bad_output() -> None:
    with pytest.raises(BadOutput, match="not JSON"):
        output_of("German", SCHEMA)
    with pytest.raises(BadOutput, match="not a JSON object"):
        output_of("[1]", SCHEMA)
    with pytest.raises(BadOutput, match="breaks the schema: \\(top\\): 'language' is a required"):
        output_of('{"tongue": "German"}', SCHEMA)


async def test_complete_reads_the_totals_back_when_the_stream_lost_them(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runs: list[list[str]] = []

    async def fake_run_once(argv: list[str], workdir: str, timeout_sec: float, env=None) -> str:  # type: ignore[no-untyped-def]
        runs.append(argv)
        assert workdir == str(tmp_path)
        if argv[:2] == ["opencode", "run"]:
            assert "OPENCODE_CONFIG_CONTENT" in env and timeout_sec == 9
            return STREAM_WITHOUT_TOTALS
        assert argv[-1] == f"sessionID={SESSION}" and timeout_sec == settings.job.usage_wait_sec
        return json.dumps(MESSAGES)

    monkeypatch.setattr(opencode, "run_once", fake_run_once)
    call = LlmCall(prompt="?", model="m/x", timeout_sec=9)

    reply = await OpencodeLlm().complete(call, str(tmp_path))

    assert reply.text == "German" and reply.output is None
    assert reply.tokens == Tokens(input=348, output=19) and reply.cost_usd == 0.0001
    assert len(runs) == 2 and "session.message.list" in runs[1]


async def test_complete_keeps_the_streams_totals_when_it_has_them(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    async def fake_run_once(argv: list[str], workdir: str, timeout_sec: float, env=None) -> str:  # type: ignore[no-untyped-def]
        assert argv[:2] == ["opencode", "run"]  # no read-back
        return "\n".join([line("text", text='{"language": "German"}'), STEP_FINISH])

    monkeypatch.setattr(opencode, "run_once", fake_run_once)
    call = LlmCall(prompt="?", model="m/x", output_schema=SCHEMA)

    reply = await OpencodeLlm().complete(call, str(tmp_path))

    assert reply.output == {"language": "German"} and reply.tokens.input == 260


def test_the_read_back_window_starts_at_the_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """The messages of earlier calls in the same folder are not this call's bill."""
    earlier = {**MESSAGES["data"][1], "time": {"created": 1_000}}
    listed = json.dumps({"data": [earlier, *MESSAGES["data"]]})
    since = datetime.fromtimestamp(SOON / 1000, tz=UTC)

    assert OpencodeHarness().parse_usage(listed, since).tokens.input == 348
