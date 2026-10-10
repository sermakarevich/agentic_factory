"""The article activities: a bad topic or a folder in use fails at once, a
good one makes the article's folder; a bad materials file fails at once."""

from pathlib import Path

import pytest
from article.contract import ArticleRequest, ArticleStructure
from article.run import Article
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

from temporal_agentic_factory.workflows.article.activities import locate_article, read_materials


def _article(tmp_path: Path, topic: str, topic_desc: str = "") -> Article:
    request = ArticleRequest(
        sketch="# Evals",
        date="2026-10-04",
        media=str(tmp_path / "media"),
        root=str(tmp_path / "topics"),
    )
    structure = ArticleStructure(
        name="evals", title="t", reader="r", topic=topic, sections=[], topic_desc=topic_desc
    )
    return Article(request=request, structure=structure)


async def test_a_good_topic_makes_the_folder_with_the_sketch(tmp_path: Path) -> None:
    (tmp_path / "topics" / "agents").mkdir(parents=True)

    found = await ActivityEnvironment().run(locate_article, _article(tmp_path, "agents"))

    assert found == str(tmp_path / "media" / "2026-10-04-evals")
    assert (Path(found) / "sketch.md").read_text(encoding="utf-8") == "# Evals"


async def test_a_new_topic_is_made_before_the_folder(tmp_path: Path) -> None:
    (tmp_path / "topics" / "agents").mkdir(parents=True)
    (tmp_path / "topics" / "index.md").write_text("- [[agents/agents|Agents]] — a\n")

    found = await ActivityEnvironment().run(
        locate_article, _article(tmp_path, "ai_cost", "Cutting the cost of AI.")
    )

    assert Path(found).is_dir()
    page = tmp_path / "topics" / "ai_cost" / "ai_cost.md"
    assert page.read_text(encoding="utf-8").startswith("# Ai Cost\n\nCutting the cost of AI.")
    assert (
        (tmp_path / "topics" / "index.md")
        .read_text(encoding="utf-8")
        .endswith("- [[ai_cost/ai_cost|Ai Cost]] — Cutting the cost of AI.\n")
    )


async def test_a_bad_topic_is_final(tmp_path: Path) -> None:
    (tmp_path / "topics" / "agents").mkdir(parents=True)

    with pytest.raises(ApplicationError) as err:
        await ActivityEnvironment().run(locate_article, _article(tmp_path, "nope"))

    assert err.value.non_retryable and err.value.type == "BadTopic"


async def test_a_folder_in_use_is_final(tmp_path: Path) -> None:
    (tmp_path / "topics" / "agents").mkdir(parents=True)
    folder = tmp_path / "media" / "2026-10-04-evals"
    folder.mkdir(parents=True)
    (folder / "article.md").write_text("x", encoding="utf-8")

    with pytest.raises(ApplicationError) as err:
        await ActivityEnvironment().run(locate_article, _article(tmp_path, "agents"))

    assert err.value.non_retryable and err.value.type == "BadFolder"


async def test_the_materials_file_is_read_back(tmp_path: Path) -> None:
    path = tmp_path / "01_why.json"
    path.write_text(
        '{"materials": [{"url": "u", "title": "t", "kind": "paper", "abstract": "a"}]}',
        encoding="utf-8",
    )

    found = await ActivityEnvironment().run(read_materials, str(path))

    assert [item.title for item in found.materials] == ["t"]


async def test_a_missing_or_malformed_materials_file_is_final(tmp_path: Path) -> None:
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")

    for path in (tmp_path / "missing.json", broken):
        with pytest.raises(ApplicationError) as err:
            await ActivityEnvironment().run(read_materials, str(path))
        assert err.value.non_retryable
