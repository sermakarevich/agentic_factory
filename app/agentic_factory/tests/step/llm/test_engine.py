from pathlib import Path

import pytest
from pydantic import BaseModel

from agentic_factory.callback import Callback
from agentic_factory.event import Event, EventKind
from agentic_factory.failure import BadOutput
from agentic_factory.settings.load import settings
from agentic_factory.step.llm.client import LlmClient, LlmReply
from agentic_factory.step.llm.contract import LlmCall, LlmResult
from agentic_factory.step.llm.engine import run
from agentic_factory.tokens import Tokens


class Verdict(BaseModel):
    language: str
    confidence: float


class Recorder(Callback):
    def __init__(self) -> None:
        self.events: list[Event] = []

    async def on_event(self, event: Event) -> None:
        self.events.append(event)


class ScriptedLlm(LlmClient):
    """Replies with a fixed answer and remembers the call it got."""

    default_model = "scripted-1"

    def __init__(self, reply: LlmReply) -> None:
        self.reply = reply
        self.calls: list[tuple[LlmCall, str]] = []

    async def complete(self, call: LlmCall, workdir: str) -> LlmReply:
        self.calls.append((call, workdir))
        return self.reply


TEXT = LlmReply(text="German", tokens=Tokens(input=20, output=3), cost_usd=0.001)
OBJECT = LlmReply(
    text='{"language": "German", "confidence": 0.9}',
    output={"language": "German", "confidence": 0.9},
    tokens=Tokens(input=30, output=12),
    cost_usd=0.002,
)


async def test_the_text_comes_back_with_the_bill_and_the_default_model(tmp_path: Path) -> None:
    client = ScriptedLlm(TEXT)
    call = LlmCall(prompt="Which language?", workdir=str(tmp_path))

    result = await run(call, Recorder(), client)

    assert result == LlmResult(
        text="German",
        model="scripted-1",
        tokens=Tokens(input=20, output=3),
        cost_usd=0.001,
        duration_sec=result.duration_sec,
    )
    ((sent, workdir),) = client.calls
    assert sent.model == "scripted-1" and workdir == str(tmp_path)


async def test_a_named_model_is_kept(tmp_path: Path) -> None:
    client = ScriptedLlm(TEXT)
    await run(LlmCall(prompt="?", model="opus", workdir=str(tmp_path)), Recorder(), client)
    ((sent, _),) = client.calls
    assert sent.model == "opus"


async def test_the_answer_is_shown_as_an_ai_event_then_finished(tmp_path: Path) -> None:
    recorder = Recorder()
    await run(LlmCall(prompt="?", workdir=str(tmp_path)), recorder, ScriptedLlm(TEXT))

    assert [e.kind for e in recorder.events] == [EventKind.AI, EventKind.FINISHED]
    ai, finished = recorder.events
    assert ai.content == "German" and ai.usage == Tokens(input=20, output=3)
    assert finished.content == "" and finished.cost_usd == 0.001


async def test_a_schema_call_shows_the_object_and_parses_it(tmp_path: Path) -> None:
    recorder = Recorder()
    call = LlmCall.for_output(Verdict, prompt="Which language?", workdir=str(tmp_path))
    assert call.output_schema is not None and "language" in call.output_schema["properties"]

    result = await run(call, recorder, ScriptedLlm(OBJECT))

    assert result.parsed(Verdict) == Verdict(language="German", confidence=0.9)
    assert recorder.events[0].content == '{"language": "German", "confidence": 0.9}'


async def test_parsing_without_an_object_or_with_the_wrong_shape_is_a_bad_output() -> None:
    with pytest.raises(BadOutput, match="no structured output"):
        LlmResult(text="German", model="m").parsed(Verdict)
    with pytest.raises(BadOutput, match="not a Verdict"):
        LlmResult(output={"language": 1}, model="m").parsed(Verdict)


async def test_the_steps_folder_is_made_when_the_call_names_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "llm"
    monkeypatch.setattr(settings.step.llm, "workdir", str(folder))
    client = ScriptedLlm(TEXT)

    await run(LlmCall(prompt="?"), Recorder(), client)

    ((_, workdir),) = client.calls
    assert workdir == str(folder) and folder.is_dir()


def test_the_defaults_come_from_the_settings() -> None:
    call = LlmCall(prompt="?")
    assert call.provider == settings.step.llm.provider
    assert call.timeout_sec == settings.step.llm.timeout_sec
    assert call.model == "" and call.system_prompt == "" and call.output_schema is None
