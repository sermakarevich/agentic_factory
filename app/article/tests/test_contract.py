"""A request carries a sketch, an optional name and topic, a date and the
folders it lands under, and takes its coders from settings unless told."""

from pathlib import Path

import factory_settings.vault
import pytest
from pydantic import ValidationError

from article.contract import ArticleRequest, Coder, Spend, media_dir
from article.settings.load import settings


def test_defaults_come_from_settings() -> None:
    request = ArticleRequest(sketch="Evals for agents")

    assert (request.name, request.topic) == ("", "")
    assert request.materials_per_section == settings.article.materials_per_section
    assert request.structurer == Coder(
        provider=settings.structurer.provider, model=settings.structurer.model
    )
    assert request.researcher.model == settings.researcher.model
    assert request.linker.provider == settings.linker.provider
    assert request.writer.model == settings.writer.model
    assert request.media == str(media_dir())


def test_media_is_under_the_vault(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(factory_settings.vault, "workdir", lambda: tmp_path)

    assert media_dir() == tmp_path / "knowledge" / "media"


@pytest.mark.parametrize(
    "fields",
    [
        {"sketch": "  "},
        {"sketch": "x", "name": "Bad Name"},
        {"sketch": "x", "topic": "Agent-Memory"},
        {"sketch": "x", "date": "4 Oct 2026"},
        {"sketch": "x", "materials_per_section": 0},
    ],
)
def test_a_bad_request_is_refused(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ArticleRequest.model_validate(fields)


def test_a_request_keeps_what_it_is_given(tmp_path: Path) -> None:
    request = ArticleRequest(
        sketch="# Evals\n- why",
        name="evals",
        topic="evaluation_and_benchmarks",
        date="2026-10-04",
        media=str(tmp_path / "media"),
        writer=Coder(provider="claude", model="sonnet"),
    )

    assert (request.name, request.topic, request.date) == (
        "evals",
        "evaluation_and_benchmarks",
        "2026-10-04",
    )
    assert request.media == str(tmp_path / "media")
    assert request.writer == Coder(provider="claude", model="sonnet")


def test_spend_adds_up() -> None:
    total = Spend(cost_usd=1.0, jobs=1) + Spend(cost_usd=0.5, input_tokens=3, jobs=1, unknown=1)

    assert total == Spend(cost_usd=1.5, input_tokens=3, jobs=2, unknown=1)
