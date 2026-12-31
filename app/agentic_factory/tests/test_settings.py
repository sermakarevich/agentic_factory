from pathlib import Path

import pytest
from factory_settings.load import load

import agentic_factory.settings.load
from agentic_factory.settings.load import settings
from agentic_factory.settings.model import Settings

FOLDER = Path(agentic_factory.settings.load.__file__).parent


def test_toml_defaults_are_typed() -> None:
    assert settings.job.provider in ("opencode", "claude")
    assert settings.step.judge.provider == "typesafe"


def test_env_overrides_a_nested_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AF_JOB__TIMEOUT_SEC", "5")
    assert load(Settings, FOLDER).job.timeout_sec == 5
    assert load(Settings, FOLDER).job.stall_sec == settings.job.stall_sec  # the rest is untouched


def test_every_knob_is_a_setting() -> None:
    assert settings.log.content_width > 0
    assert settings.job.failure_tail_chars > 0
    assert settings.job.stop_wait_sec == 5
    assert settings.harness.agy.default_model == "gemini-4-neon-high"
    assert settings.harness.pi.default_model == "opencode-go/muse-ember-1.1"
    assert settings.harness.claude.autocompact_min_tokens >= 100_000
    assert settings.step.judge.timeout_sec > 0
    assert settings.step.judge.typesafe.price_per_m_input_usd > 0
    assert settings.step.llm.provider in ("claude", "opencode")
    assert settings.step.llm.timeout_sec > 0 and settings.step.llm.workdir
    assert settings.step.llm.system_prompt
    assert settings.step.llm.claude.schema_turns >= 2 and settings.step.llm.claude.default_model
    assert settings.step.llm.opencode.agent and settings.step.llm.opencode.default_model
