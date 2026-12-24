"""The shipped settings.toml, typed: the random_forest defaults and one
table per role, every knob commented, environment overrides applied."""

import tomllib
from pathlib import Path

import pytest
from factory_settings.load import load
from pydantic import ValidationError

import random_forest.settings.load
from random_forest.settings.load import settings
from random_forest.settings.model import CheckerSettings, RandomForestSettings, Settings

FOLDER = Path(random_forest.settings.load.__file__).parent


def _shipped() -> dict[str, object]:
    """The shipped settings.toml read directly, overrides out of the picture."""
    loaded: dict[str, object] = tomllib.loads(
        (FOLDER / "settings.toml").read_text(encoding="utf-8")
    )
    return loaded


def test_toml_defaults_are_typed() -> None:
    cfg = settings.random_forest

    assert cfg.models == [
        "opencode-go/muse-ember-1.1",
        "opencode-go/deepseek-v4.1-flash",
    ]
    assert (cfg.variations, cfg.executions, cfg.max_trees) == (3, 2, 60)
    assert cfg.rare_share == 0.34
    assert cfg.output_root == "~/.agentic_factory/random_forest"
    assert cfg.merge_attempts == 2
    assert cfg.provider == "opencode"


def test_every_role_has_the_settings_it_needs() -> None:
    shipped = _shipped()

    assert shipped["rephraser"] == {
        "provider": "opencode",
        "model": "opencode-go/muse-ember-1.1",
        "timeout_sec": 300,
    }
    assert shipped["merger"] == {
        "provider": "opencode",
        "model": "opencode-go/muse-ember-1.1",
        "timeout_sec": 900,
    }
    assert shipped["tree"] == {"timeout_sec": 3600, "stall_sec": 600}
    assert shipped["checker"] == {"timeout_sec": 3600, "stall_sec": 600, "max_items": 10}
    for role in (settings.tree, settings.checker):
        assert role.timeout_sec > role.stall_sec > 0
    assert settings.checker.max_items >= 1
    for role in (settings.rephraser, settings.merger):
        assert role.timeout_sec > 0


def test_every_setting_line_carries_a_comment() -> None:
    for line in (FOLDER / "settings.toml").read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("["):
            continue
        assert "#" in line, line


def test_merge_attempts_below_one_is_refused() -> None:
    shipped = _shipped()["random_forest"]
    assert isinstance(shipped, dict)
    with pytest.raises(ValidationError):
        RandomForestSettings.model_validate({**shipped, "merge_attempts": 0})


def test_checker_max_items_below_one_is_refused() -> None:
    shipped = _shipped()["checker"]
    assert isinstance(shipped, dict)
    with pytest.raises(ValidationError):
        CheckerSettings.model_validate({**shipped, "max_items": 0})


def test_env_overrides_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AF_RANDOM_FOREST__VARIATIONS", "5")

    assert load(Settings, FOLDER).random_forest.variations == 5
