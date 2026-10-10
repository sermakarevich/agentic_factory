"""The judge's two questions name the section, its answers become a grade,
and only the best graded materials of a section are kept."""

import pytest

from article.contract import Material, Section, SectionKind
from article.grade import QUESTIONS, graded, judge_questions, judge_state, kept, materials_kept

SECTION = Section(
    nn="01", slug="why", title="Why evals", question="Why measure agents?", points=["p1", "p2"]
)


def _material(
    url: str, relevance: float | None, authority: str = "unknown", origin: str = ""
) -> Material:
    return Material(
        url=url,
        title=url,
        kind="paper",
        abstract="a",
        origin=origin,
        relevance=relevance,
        authority=authority,
    )


def test_the_relevance_question_names_the_section_and_leaves_the_template() -> None:
    questions = judge_questions(SECTION)

    assert "'Why evals'" in questions["relevance"]["question"]
    assert "Why measure agents?" in questions["relevance"]["question"]
    assert "{title}" in QUESTIONS["relevance"]["question"]


def test_the_judge_reads_the_section_and_the_material() -> None:
    state = judge_state(_material("u", None), SECTION)

    assert state["section"]["points"] == ["p1", "p2"]
    assert set(state["material"]) == {"url", "title", "kind", "abstract", "origin"}


def test_answers_become_a_grade() -> None:
    material = graded(_material("u", None), {"relevance": 3, "authority": "peer-reviewed"})

    assert (material.relevance, material.authority) == (1.0, "peer-reviewed")


def test_kept_cuts_below_the_floor_and_orders_the_rest() -> None:
    materials = [
        _material("low", 0.3),
        _material("web", 1.0, "established-blog"),
        _material("paper", 1.0, "peer-reviewed"),
        _material("kb", 1.0, "established-blog", origin="knowledge/x"),
        _material("mid", 0.66),
    ]

    best = kept(materials, per_section=3, min_relevance=0.5)

    assert [item.url for item in best] == ["paper", "kb", "web"]


def test_an_ungraded_material_is_a_mistake() -> None:
    with pytest.raises(ValueError, match="never graded"):
        kept([_material("u", None)], per_section=1, min_relevance=0.0)


@pytest.mark.parametrize(
    ("kind", "count"),
    [(SectionKind.research, 3), (SectionKind.explain, 2), (SectionKind.pointer, 0)],
)
def test_how_many_materials_a_section_keeps_follows_its_kind(kind: SectionKind, count: int) -> None:
    section = SECTION.model_copy(update={"kind": kind, "notes": "n"})

    assert materials_kept(section, per_research=3, per_explain=2) == count


def test_an_explain_section_never_keeps_more_than_a_research_one() -> None:
    section = SECTION.model_copy(update={"kind": SectionKind.explain, "notes": "n"})

    assert materials_kept(section, per_research=1, per_explain=2) == 1
