from pathlib import Path

import pytest
from factory_settings.load import load

import article.settings.load
from article.settings.load import settings
from article.settings.model import Settings

FOLDER = Path(article.settings.load.__file__).parent


def test_toml_defaults_are_typed() -> None:
    cfg = settings.article
    assert cfg.media == "knowledge/media"
    assert cfg.candidates_min <= cfg.candidates_max
    assert 0 <= cfg.min_relevance <= 1
    assert cfg.materials_per_section >= 1


def test_the_rules_and_example_are_vault_relative_paths() -> None:
    cfg = settings.article
    assert cfg.rules == "skills/writing/article.md"
    assert cfg.teaching_rules == "skills/tutorial/rules.md"
    assert not any(path.startswith("/") for path in (cfg.rules, cfg.teaching_rules, cfg.example))


def test_env_overrides_a_nested_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AF_ARTICLE__MATERIALS_PER_SECTION", "5")
    assert load(Settings, FOLDER).article.materials_per_section == 5


def test_every_role_has_the_coder_asked_for() -> None:
    assert (settings.structurer.provider, settings.structurer.model) == (
        "claude",
        "claude-fable-5-1",
    )
    assert (settings.researcher.provider, settings.researcher.model) == ("claude", "opus")
    assert settings.linker.provider == "opencode"
    assert (settings.writer.provider, settings.writer.model) == ("claude", "claude-fable-5-1")
    for role in (settings.structurer, settings.researcher, settings.linker, settings.writer):
        assert role.timeout_sec > role.stall_sec > 0
