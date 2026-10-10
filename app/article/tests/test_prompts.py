"""Every template renders from one run's state with no placeholder left,
with absolute paths and the author's choices pinned."""

import pytest

from article.contract import (
    ArticleRequest,
    ArticleStructure,
    MaterialOutcome,
    MaterialStatus,
    Section,
    SectionKind,
)
from article.prompts.prompt import FOLDER, prompt
from article.run import Article

SECTIONS = [
    Section(
        nn="01",
        slug="why",
        title="Why evals",
        kind=SectionKind.explain,
        question="Why measure?",
        points=["p1", "p2"],
        notes="We measure because vibes lie.",
    ),
    Section(
        nn="02", slug="judges", title="Judges", question="Who grades?", points=["p"], parent="01"
    ),
    Section(
        nn="03",
        slug="see_also",
        title="See also",
        kind=SectionKind.pointer,
        question="Where is more?",
        points=[],
        notes="Summary of the agents article, I insert the link.",
        pointer_to="knowledge/media/2026-10-01-agents",
    ),
]
ARTICLE = Article(
    request=ArticleRequest(
        sketch="# Evals\n- why\n  - judges",
        date="2026-10-04",
        media="/kb/knowledge/media",
        root="/kb/knowledge/research_topics",
    ),
    structure=ArticleStructure(
        name="evals",
        title="How to eval agents",
        reader="r",
        topic="evaluation",
        sections=SECTIONS,
        author_instructions="Two references per section at most.",
        notes_to_author=["01: 'vibes' is slang"],
    ),
)
MATERIALS = [
    MaterialOutcome(
        key="src-01",
        sections=["01", "02"],
        url="https://a",
        title="A",
        status=MaterialStatus.distilled,
        path="/kb/knowledge/research_topics/evaluation/A",
    ),
    MaterialOutcome(
        key="src-02",
        sections=["02"],
        url="https://b",
        title="B",
        status=MaterialStatus.skipped,
        reason="dead link",
    ),
]
NAMES = sorted(path.stem for path in FOLDER.glob("*.md"))


def test_every_job_has_a_template() -> None:
    assert NAMES == ["links", "research", "structure", "write"]


@pytest.mark.parametrize("name", NAMES)
def test_a_template_renders_with_no_placeholder_left(name: str) -> None:
    text = prompt(name, ARTICLE, section=SECTIONS[1], materials=MATERIALS)

    assert "$" not in text


def test_the_structure_job_gets_the_sketch_and_the_rules() -> None:
    text = prompt("structure", ARTICLE)

    assert "# Evals\n- why\n  - judges" in text
    assert "skills/writing/article.md`" in text
    assert "The author chose" not in text


def test_the_structure_job_keeps_the_authors_name_and_topic() -> None:
    request = ARTICLE.request.model_copy(update={"name": "mine", "topic": "agents"})
    text = prompt("structure", Article(request=request))

    assert "The author chose `mine`" in text
    assert "The author chose `agents`" in text


def test_the_structure_job_sees_the_topics_that_exist() -> None:
    text = prompt("structure", ARTICLE.model_copy(update={"topics": ["agents", "evals"]}))

    assert "folders that exist under `/kb/knowledge/research_topics`: `agents`, `evals`." in text
    assert "fill `topic_title` (display title) and `topic_desc`" in text


def test_a_new_topic_the_author_chose_is_described_by_the_structure_job() -> None:
    request = ARTICLE.request.model_copy(update={"topic": "ai_cost"})
    text = prompt("structure", Article(request=request, topics=["agents", "evals"]))

    assert "The author chose `ai_cost`, a topic that does not exist yet" in text
    assert "fill `topic_title` and `topic_desc` for it" in text


def test_a_research_job_gets_its_section_and_its_file() -> None:
    text = prompt("research", ARTICLE, section=SECTIONS[1])

    assert "- title: Judges" in text
    assert "- kind: research" in text
    assert "  - p" in text
    assert "/kb/knowledge/media/2026-10-04-evals/research/02_judges.json" in text
    assert "  - 02 Judges: Who grades?" in text
    assert "back, refute or explain these points" in text
    assert "Two references per section at most." in text


def test_an_explain_sections_research_looks_for_references_only() -> None:
    text = prompt("research", ARTICLE, section=SECTIONS[0])

    assert "- kind: explain" in text
    assert "<notes>\nWe measure because vibes lie.\n</notes>" in text
    assert "best references for what the author says" in text
    assert "back, refute or explain" not in text


def test_the_structure_job_is_told_to_keep_the_sketch_and_do_no_research() -> None:
    text = prompt("structure", ARTICLE)

    assert "One heading, layer or topic of the sketch is one section" in text
    assert "This job does no research" in text
    assert "notes_to_author" in text and "author_instructions" in text


def test_the_links_job_gets_the_materials_table() -> None:
    text = prompt("links", ARTICLE, materials=MATERIALS)

    assert (
        "| src-01 | 01, 02 | A | https://a | distilled | "
        "/kb/knowledge/research_topics/evaluation/A |" in text
    )
    assert "| skipped | dead link |" in text
    assert "/kb/knowledge/media/2026-10-04-evals/index.md" in text


def test_the_writer_gets_the_authors_notes_per_section() -> None:
    text = prompt("write", ARTICLE)

    assert "### 01 Why evals\nkind: explain; question: Why measure?" in text
    assert "<notes>\nWe measure because vibes lie.\n</notes>" in text
    assert "#### 02 Judges\nkind: research" in text
    assert "<notes>\n(none)\n</notes>" in text
    assert "kind: pointer; pointer_to: `knowledge/media/2026-10-01-agents`" in text
    assert "Two references per section at most." in text
    assert "- 01: 'vibes' is slang" in text


def test_the_writer_gets_every_place_it_writes() -> None:
    text = prompt("write", ARTICLE)

    assert "/kb/knowledge/media/2026-10-04-evals/article.md" in text
    assert "/kb/knowledge/media/index.md" in text
    assert "/kb/knowledge/research_topics/evaluation/evaluation.md" in text
    assert "[2026-10-04-evals/index.md](2026-10-04-evals/index.md)" in text


def test_the_writer_keeps_notes_to_the_author_out_of_the_article() -> None:
    text = prompt("write", ARTICLE)

    assert "/kb/knowledge/media/2026-10-04-evals/notes_to_author.md" in text
    assert "never go into the article" in text
    assert "## Notes to the author" not in text


def test_a_section_the_author_asked_to_extend_is_researched_and_written_for_gaps() -> None:
    section = SECTIONS[0].model_copy(update={"extend": True})
    article = ARTICLE.model_copy(
        update={"structure": ARTICLE.structure.model_copy(update={"sections": [section]})}
    )

    research = prompt("research", article, section=section)
    write = prompt("write", article)

    assert "best references for what the author says" in research
    assert "show what the list is missing" in research
    assert "extend: the author's list is a direction, complete it" in write
