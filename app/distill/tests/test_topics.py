from pathlib import Path

import pytest

from distill import topics


@pytest.fixture
def research_topics(tmp_path: Path) -> Path:
    for name in ("agents", "storage", ".obsidian"):
        (tmp_path / name).mkdir()
    (tmp_path / "index.md").write_text("")
    return tmp_path


def test_existing_topics_are_the_folders(research_topics: Path) -> None:
    assert topics.existing_topics(research_topics) == ["agents", "storage"]


def test_a_known_topic_passes(research_topics: Path) -> None:
    assert topics.validate_topic(" agents ", research_topics) == "agents"


@pytest.mark.parametrize("value", ["", "Agents", "agent-tools"])
def test_a_badly_formed_topic_is_refused(research_topics: Path, value: str) -> None:
    with pytest.raises(ValueError, match="topic"):
        topics.validate_topic(value, research_topics)


def test_an_unknown_topic_lists_the_known_ones(research_topics: Path) -> None:
    with pytest.raises(ValueError, match="agents, storage"):
        topics.validate_topic("compute", research_topics)


def test_an_unknown_topic_says_how_to_create_it(research_topics: Path) -> None:
    with pytest.raises(ValueError, match="ai add topic compute --desc"):
        topics.validate_topic("compute", research_topics)


def test_a_topic_is_looked_for_under_the_root_given(tmp_path: Path) -> None:
    (tmp_path / "custom" / "agents").mkdir(parents=True)
    (tmp_path / "other").mkdir()

    assert topics.validate_topic("agents", tmp_path / "custom") == "agents"
    with pytest.raises(ValueError, match=f"under {tmp_path / 'other'}/"):
        topics.validate_topic("agents", tmp_path / "other")


def test_a_new_topic_is_made_like_ai_add_topic_does(research_topics: Path) -> None:
    folder = topics.create_topic(research_topics, "ai_cost", "Cutting the cost of AI.")

    assert folder == research_topics / "ai_cost"
    assert (
        folder / "ai_cost.md"
    ).read_text() == "# Ai Cost\n\nCutting the cost of AI.\n\n## Papers\n"
    assert (research_topics / "index.md").read_text() == (
        "- [[ai_cost/ai_cost|Ai Cost]] — Cutting the cost of AI.\n"
    )
    assert topics.validate_topic("ai_cost", research_topics) == "ai_cost"


def test_a_new_topic_takes_the_title_given(research_topics: Path) -> None:
    topics.create_topic(research_topics, "ai_cost", "desc", title="AI Cost Optimisation")

    assert (
        (research_topics / "ai_cost" / "ai_cost.md")
        .read_text()
        .startswith("# AI Cost Optimisation\n")
    )


def test_an_existing_topic_is_left_alone(research_topics: Path) -> None:
    (research_topics / "agents" / "agents.md").write_text("# Agents\nmine\n")

    topics.create_topic(research_topics, "agents", "new desc")

    assert (research_topics / "agents" / "agents.md").read_text() == "# Agents\nmine\n"
    assert (research_topics / "index.md").read_text() == ""


@pytest.mark.parametrize("topic, desc", [("Bad-Topic", "desc"), ("ai_cost", "  ")])
def test_a_topic_without_a_proper_name_or_description_is_not_made(
    research_topics: Path, topic: str, desc: str
) -> None:
    with pytest.raises(ValueError, match="topic"):
        topics.create_topic(research_topics, topic, desc)
