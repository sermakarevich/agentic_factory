"""A request carries the task, the models, the sizes and the two folders,
defaults from settings, and every bad shape is refused with a clear reason.
`model_of` splits a model text at its first colon unless a slash says the
colon belongs to the name."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from random_forest.contract import (
    Group,
    Importance,
    Item,
    Model,
    RandomForestRequest,
    Spend,
    Tree,
    Vote,
    WhyRare,
    Wordings,
    model_of,
)
from random_forest.settings.load import settings


def _request(**overrides: object) -> RandomForestRequest:
    """A valid request on `/work` writing to `/out`, with `overrides` applied."""
    fields: dict[str, object] = {
        "prompt": "Find the bugs in this file",
        "workdir": "/work",
        "output_dir": "/out",
    }
    fields.update(overrides)
    return RandomForestRequest.model_validate(fields)


def test_defaults_come_from_settings() -> None:
    request = RandomForestRequest(prompt="Find bugs", workdir="/work", output_dir="/out")

    assert [model.label for model in request.models] == [
        model_of(name).label for name in settings.random_forest.models
    ]
    assert request.variations == settings.random_forest.variations
    assert request.executions == settings.random_forest.executions
    assert request.rare_share == settings.random_forest.rare_share


def test_a_request_must_name_its_own_output_folder() -> None:
    """A shared default would let one run overwrite another's files."""
    with pytest.raises(ValidationError, match="output_dir"):
        RandomForestRequest.model_validate({"prompt": "Find bugs", "workdir": "/work"})


def test_a_request_keeps_what_it_is_given() -> None:
    request = _request(
        models=["claude:alpha", Model(provider="opencode", name="beta")],
        variations=2,
        executions=3,
        rare_share=0.25,
    )

    assert request.models == [
        Model(provider="claude", name="alpha"),
        Model(provider="opencode", name="beta"),
    ]
    assert (request.variations, request.executions, request.rare_share) == (2, 3, 0.25)


@pytest.mark.parametrize(
    "text, provider, name",
    [
        ("claude:haiku", "claude", "haiku"),
        ("claude:haiku:v2", "claude", "haiku:v2"),
        ("opencode-go/muse-ember-1.1", "opencode", "opencode-go/muse-ember-1.1"),
        ("ollama/qwen3.8:27b", "opencode", "ollama/qwen3.8:27b"),
        ("provider/model:with:colons", "opencode", "provider/model:with:colons"),
        ("plain-model", "opencode", "plain-model"),
    ],
)
def test_model_of_reads_a_model_text(text: str, provider: str, name: str) -> None:
    model = model_of(text)

    expected_provider = settings.random_forest.provider if provider == "opencode" else provider
    # the settings default is "opencode" in the shipped toml; read it, don't assume it
    if "/" not in text.split(":", 1)[0] and ":" in text:
        expected_provider = provider
    assert (model.provider, model.name) == (expected_provider, name)


def test_an_ollama_name_keeps_its_colon_and_takes_the_default_provider() -> None:
    model = model_of("ollama/qwen3.8:27b")

    assert model.provider == settings.random_forest.provider
    assert model.name == "ollama/qwen3.8:27b"
    assert model.label == "ollama-qwen3.8:27b"


@pytest.mark.parametrize("text", ["", "   ", "claude:", ":haiku"])
def test_model_of_refuses_an_empty_name(text: str) -> None:
    with pytest.raises(ValueError, match="non-empty|provider and a model"):
        model_of(text)


@pytest.mark.parametrize(
    "overrides",
    [
        {"prompt": "  "},
        {"prompt": ""},
        {"models": []},
        {"models": ["claude:x", "opencode:x"]},
        {"models": ["claude:x", "claude:x"]},
        {"variations": 0},
        {"variations": -1},
        {"executions": 0},
        {"workdir": "relative/work"},
        {"workdir": ""},
        {"output_dir": "relative/out"},
        {"rare_share": 0},
        {"rare_share": 1},
        {"rare_share": -0.1},
        {"rare_share": 1.5},
    ],
)
def test_a_bad_request_is_refused(overrides: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        _request(**overrides)


def test_more_trees_than_max_trees_says_how_many_and_the_limit() -> None:
    with pytest.raises(ValueError, match="80 trees requested.*max_trees 60"):
        _request(models=["claude:a", "claude:b"], variations=20, executions=2)


def test_the_output_folder_may_not_be_the_workdir_or_inside_it(tmp_path: Path) -> None:
    workdir = tmp_path / "work"

    with pytest.raises(ValueError, match="inside workdir"):
        _request(workdir=str(workdir), output_dir=str(workdir))
    with pytest.raises(ValueError, match="inside workdir"):
        _request(workdir=str(workdir), output_dir=str(workdir / "out"))
    with pytest.raises(ValueError, match="inside output_dir"):
        _request(workdir=str(workdir / "inner"), output_dir=str(workdir))


def test_the_output_folder_may_be_next_to_the_workdir(tmp_path: Path) -> None:
    request = _request(workdir=str(tmp_path / "work"), output_dir=str(tmp_path / "out"))

    assert request.output_dir == str(tmp_path / "out")


def test_tilde_folders_are_expanded_before_the_absolute_check() -> None:
    request = _request(workdir="~/work", output_dir="~/out")

    assert request.workdir == str(Path.home() / "work")
    assert request.output_dir == str(Path.home() / "out")


def test_a_tree_is_named_by_its_model_wording_and_execution() -> None:
    tree = Tree(model=model_of("opencode-go/muse-ember-1.1"), wording=2, execution=3)

    assert tree.name == "tree/opencode-go-muse-ember-1.1/w2/e3"


def test_a_tree_wording_and_execution_count_from_1() -> None:
    with pytest.raises(ValueError):
        Tree(model=model_of("claude:a"), wording=0, execution=1)
    with pytest.raises(ValueError):
        Tree(model=model_of("claude:a"), wording=1, execution=0)


def test_spend_adds_up() -> None:
    total = Spend(cost_usd=1.0, jobs=1, cache_read_tokens=4, cache_write_tokens=1) + Spend(
        cost_usd=0.5, input_tokens=3, cache_read_tokens=2, cache_write_tokens=5, jobs=1, unknown=1
    )

    assert total == Spend(
        cost_usd=1.5,
        input_tokens=3,
        cache_read_tokens=6,
        cache_write_tokens=6,
        jobs=2,
        unknown=1,
    )


@pytest.mark.parametrize(
    "fields",
    [
        {"title": "  ", "detail": "d", "importance": "important"},
        {"title": "t", "detail": "", "importance": "important"},
        {"title": "t", "detail": "d"},
        {"title": "t", "detail": "d", "importance": "huge"},
    ],
)
def test_a_bad_item_title_detail_or_importance_is_refused(fields: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        Item.model_validate(fields)


def test_a_valid_item_accepts_every_importance_level() -> None:
    for level in Importance:
        item = Item(title="t", detail="d", importance=level)
        assert item.importance is level


def test_a_blank_vote_reason_is_refused() -> None:
    with pytest.raises(ValidationError):
        Vote.model_validate(
            {"item": "I02", "keep": True, "why": WhyRare.valuable.value, "reason": " "}
        )


def test_a_blank_group_title_or_wording_is_not_refused() -> None:
    # only what a tree or checker submits is pattern-checked; a group title
    # may be blank (the longest member's title then stands in) and a wording
    # may be blank (it is dropped when the wordings are built)
    assert Group(title="", members=["f1"]).title == ""
    assert Wordings(wordings=[""]).wordings == [""]
