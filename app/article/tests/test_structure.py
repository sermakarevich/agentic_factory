"""A structure is researched only when its sections are named once, nest
under real sections and each makes a point."""

from article.contract import ArticleStructure, Section, SectionKind
from article.structure import structure_problems


def _section(nn: str, slug: str, parent: str = "", points: list[str] | None = None) -> Section:
    return Section(
        nn=nn,
        slug=slug,
        title=slug,
        parent=parent,
        question=f"what is {slug}?",
        points=["a point"] if points is None else points,
    )


def _structure(
    sections: list[Section], name: str = "evals", topic: str = "evals"
) -> ArticleStructure:
    return ArticleStructure(name=name, title="t", reader="r", topic=topic, sections=sections)


def test_a_good_structure_has_no_problems() -> None:
    sections = [_section("01", "why"), _section("02", "how"), _section("03", "judges", "02")]

    assert structure_problems(_structure(sections)) == []


def test_no_sections_is_one_problem() -> None:
    assert structure_problems(_structure([])) == ["the structure has no sections"]


def test_every_problem_is_named() -> None:
    sections = [
        _section("01", "why"),
        _section("01", "why"),
        _section("02", "Bad Slug", parent="09"),
        _section("03", "self", parent="03", points=[]),
    ]

    problems = structure_problems(_structure(sections, name="Evals!", topic="Bad-Topic"))

    assert any("name must be" in item for item in problems)
    assert any("topic must be" in item for item in problems)
    assert "section nn '01' is used 2 times" in problems
    assert "section slug 'why' is used 2 times" in problems
    assert any(item.startswith("section 02: slug:") for item in problems)
    assert "section 02: parent '09' is no section" in problems
    assert "section 03: parent '03' is no section" in problems
    assert "section 03: no points" in problems


def test_a_pointer_section_needs_notes_not_points() -> None:
    pointer = Section(
        nn="02",
        slug="see_evals",
        title="Evals",
        kind=SectionKind.pointer,
        question="where?",
        points=[],
        notes="summary of the evals article, I insert the link",
    )

    assert structure_problems(_structure([_section("01", "why"), pointer])) == []


def test_a_section_made_from_the_authors_notes_must_carry_them() -> None:
    explain = _section("01", "model").model_copy(update={"kind": SectionKind.explain})
    pointer = _section("02", "evals").model_copy(update={"kind": SectionKind.pointer})

    problems = structure_problems(_structure([explain, pointer]))

    assert problems == [
        "section 01: a explain section with no author notes",
        "section 02: a pointer section with no author notes",
    ]


def test_an_added_section_can_only_be_researched() -> None:
    added = _section("01", "gap").model_copy(
        update={"kind": SectionKind.explain, "added": True, "notes": "n"}
    )

    assert structure_problems(_structure([added])) == [
        "section 01: an added section cannot be explain"
    ]


def test_a_new_topic_needs_its_description_to_be_created() -> None:
    structure = _structure([_section("01", "why")], topic="evals")

    assert structure_problems(structure, ["agents", "evals"]) == []
    problems = structure_problems(structure, ["agents", "harness"])
    assert problems == [
        "topic 'evals' is no research_topics folder (existing: agents, harness) "
        "and topic_desc is empty, so it cannot be created"
    ]

    described = structure.model_copy(update={"topic_desc": "How agents are graded."})
    assert structure_problems(described, ["agents", "harness"]) == []
