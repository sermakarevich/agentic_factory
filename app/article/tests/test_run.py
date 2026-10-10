"""Where an article lands, the folder check that refuses to write over one,
the kept materials named once, and the state the prompts read."""

from pathlib import Path

import factory_settings.vault
import pytest

from article.contract import (
    ArticleRequest,
    ArticleStructure,
    Indexed,
    Material,
    MaterialStatus,
    PlannedMaterial,
    Section,
    SectionMaterials,
    Spend,
    Written,
)
from article.run import Article, linked, located_dir, planned

SECTIONS = [
    Section(nn="01", slug="why", title="Why", question="q1", points=["p"]),
    Section(nn="02", slug="how", title="How", question="q2", points=["p"], parent="01"),
]
STRUCTURE = ArticleStructure(
    name="evals", title="Evals", reader="r", topic="evaluation", sections=SECTIONS
)
ARTICLE = Article(
    request=ArticleRequest(
        sketch="s", date="2026-10-04", media="/kb/knowledge/media", root="/kb/research_topics"
    ),
    structure=STRUCTURE,
)


def test_a_new_folder_gets_research_and_the_sketch(tmp_path: Path) -> None:
    folder = located_dir(tmp_path / "2026-10-04-evals", "# Evals")

    assert (folder / "research").is_dir()
    assert (folder / "sketch.md").read_text(encoding="utf-8") == "# Evals"


def test_an_empty_folder_is_reused(tmp_path: Path) -> None:
    (tmp_path / "evals").mkdir()

    assert located_dir(tmp_path / "evals", "s") == tmp_path / "evals"


@pytest.mark.parametrize(
    "name", ["article.md", "sketch.md", "notes_to_author.md", "research/01_why.json"]
)
def test_a_folder_with_a_run_in_it_is_refused(tmp_path: Path, name: str) -> None:
    (tmp_path / "evals" / "research").mkdir(parents=True)
    (tmp_path / "evals" / name).write_text("x", encoding="utf-8")

    with pytest.raises(ValueError, match=f"already holds an article run: {name}"):
        located_dir(tmp_path / "evals", "s")


def test_the_authors_own_files_in_the_folder_are_kept(tmp_path: Path) -> None:
    """Notes, a draft index.md and surveys under research/ are the author's prep, not a run."""
    folder = tmp_path / "evals"
    (folder / "research").mkdir(parents=True)
    for name, text in [
        ("scetch.md", "mine"),
        ("index.md", "# draft"),
        ("research/research_context.md", "survey"),
    ]:
        (folder / name).write_text(text, encoding="utf-8")

    assert located_dir(folder, "s") == folder

    assert (folder / "scetch.md").read_text(encoding="utf-8") == "mine"
    assert (folder / "index.md").read_text(encoding="utf-8") == "# draft"
    assert (folder / "research" / "research_context.md").read_text(encoding="utf-8") == "survey"
    assert (folder / "sketch.md").read_text(encoding="utf-8") == "s"


def test_a_bad_folder_name_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="name must be"):
        located_dir(tmp_path / "Bad Name", "s")


def test_the_paths_follow_the_structure_unless_the_request_names_them() -> None:
    assert ARTICLE.folder == Path("/kb/knowledge/media/2026-10-04-evals")
    assert ARTICLE.media_index == Path("/kb/knowledge/media/index.md")
    assert ARTICLE.topic_page == Path("/kb/research_topics/evaluation/evaluation.md")
    assert ARTICLE.materials_path(SECTIONS[1]) == ARTICLE.folder / "research" / "02_how.json"

    named = ARTICLE.model_copy(
        update={"request": ARTICLE.request.model_copy(update={"name": "mine", "topic": "agents"})}
    )
    assert named.folder.name == "2026-10-04-mine"
    assert named.topic == "agents"


def test_planned_names_each_material_once_with_all_its_sections() -> None:
    shared = Material(url="https://a", title="A", kind="paper", abstract="")
    entry = Material(url="", title="K", kind="kb", abstract="", origin="knowledge/x/K")
    kept = [
        SectionMaterials(nn="01", materials=[shared, entry]),
        SectionMaterials(nn="02", materials=[shared]),
    ]

    assert planned(kept) == [
        PlannedMaterial(key="src-01", sections=["01", "02"], url="https://a", title="A"),
        PlannedMaterial(key="kb-01", sections=["01"], url="", title="K", origin="knowledge/x/K"),
    ]


def test_a_kb_entry_is_linked_at_its_vault_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(factory_settings.vault, "workdir", lambda: tmp_path)
    material = PlannedMaterial(
        key="kb-01", sections=["01"], url="", title="K", origin="knowledge/K"
    )

    outcome = linked(material)

    assert (outcome.status, outcome.path) == (MaterialStatus.linked, str(tmp_path / "knowledge/K"))


def test_the_outcome_carries_the_run() -> None:
    run = Article(request=ARTICLE.request).structured(STRUCTURE, Spend(cost_usd=1.0, jobs=1))

    outcome = run.outcome(Indexed(index_path="/i.md"), Written(article_path="/a.md", words=900))

    assert (outcome.folder, outcome.words) == ("/kb/knowledge/media/2026-10-04-evals", 900)
    assert outcome.structure == STRUCTURE
    assert outcome.spend.jobs == 1
