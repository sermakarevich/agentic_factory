"""The ledger: one row per candidate in the recipe's eight columns, with a
separator row so it renders, links that resolve from the run folder, and
an earlier ledger merged in on a re-run."""

from pathlib import Path

import pytest
from factory_settings import vault

from research.contract import (
    Candidate,
    PlannedSource,
    ResearchPlan,
    ResearchRequest,
    Scores,
    SourceOutcome,
    SourceStatus,
    Status,
)
from research.ledger import HEADER, SEPARATOR, entry_link, ledger, merged, origin_link
from research.run import Research

ROOT = "/kb/knowledge/research_topics/agents"


def _candidate(name: str, status: Status, origin: str = "", score: float | None = 0.5) -> Candidate:
    return Candidate(
        url=f"https://example.com/{name}",
        title=f"Title {name} | piped",
        kind="paper",
        authors="Ada",
        date="2026-01-01",
        venue="arXiv",
        abstract="x",
        status=status,
        origin=origin,
        scores=None
        if score is None
        else Scores(relevance=score, kind="survey", authority="unknown"),
    )


def _outcome(name: str, status: SourceStatus, path: str = "", reason: str = "") -> SourceOutcome:
    return SourceOutcome(
        key=name,
        url=f"https://example.com/{name}",
        title=name,
        status=status,
        path=path,
        reason=reason,
    )


RESEARCH = Research(
    request=ResearchRequest(topics=["agents"], focus="What works?", root=ROOT),
    target_dir=f"{ROOT}/research/2026-10-09",
    candidates=[
        _candidate("a", Status.shortlist),
        _candidate("b", Status.shortlist),
        _candidate("c", Status.shortlist),
        _candidate("d", Status.reserve, score=0.4),
        _candidate("e", Status.in_kb, origin="research/Old", score=None),
    ],
    plan=ResearchPlan(
        sources=[
            PlannedSource(
                key="src-01", url="https://example.com/a", title="a", kind="paper", subtopic="one"
            ),
        ],
        subtopics=[],
        lenses=[],
    ),
    sources=[
        _outcome("a", SourceStatus.succeeded, path=f"{ROOT}/Alpha"),
        _outcome("b", SourceStatus.skipped, reason="fetch failed: 404 | gone"),
    ],
)


def test_the_ledger_has_the_recipes_columns_and_a_separator_row() -> None:
    lines = ledger(RESEARCH).splitlines()

    assert lines[:2] == [HEADER, SEPARATOR]
    assert len(lines) == 2 + len(RESEARCH.candidates)


def test_every_status_the_recipe_names_has_its_row() -> None:
    rows = ledger(RESEARCH).splitlines()[2:]

    assert rows[0] == (
        "| 1 | processed | survey | 0.5 | [Title a \\| piped](https://example.com/a) | one | "
        "[[../../Alpha/summary]] |  |"
    )
    assert (
        rows[1].startswith("| 2 | unreachable | survey | 0.5 | ")
        and "fetch failed: 404 \\| gone" in rows[1]
    )
    assert rows[2].startswith("| 3 | unreachable |") and "no distill run" in rows[2]
    assert rows[3].startswith("| 4 | reserve | survey | 0.4 |")
    assert rows[4].endswith(
        "| in_kb | paper |  | [Title e \\| piped](https://example.com/e) |  |  | "
        + origin_link("research/Old")
        + " |"
    )


def test_a_rerun_keeps_old_rows_and_replaces_the_ones_it_saw_again() -> None:
    old = "\n".join(
        [
            HEADER,
            SEPARATOR,
            "| 1 | processed | paper | 0.9 | [Kept](https://example.com/kept) | x | "
            "[[../../Kept/summary]] |  |",
            "| 2 | unreachable | paper | 0.9 | [Title a](https://example.com/a) |  | 404 |  |",
        ]
    )

    rows = merged(old, ledger(RESEARCH)).splitlines()

    assert rows[:2] == [HEADER, SEPARATOR]
    assert rows[2].startswith("| 1 | processed | paper | 0.9 | [Kept]")
    assert rows[3].startswith("| 2 | processed | survey | 0.5 | [Title a")
    assert len(rows) == 2 + 1 + len(RESEARCH.candidates)
    assert merged("", ledger(RESEARCH)).splitlines()[2:] == ledger(RESEARCH).splitlines()[2:]


def test_an_entry_under_the_root_links_relative_to_the_file(tmp_path: Path) -> None:
    assert entry_link(f"{ROOT}/Alpha", ROOT, "../..") == "[[../../Alpha/summary]]"
    assert entry_link(f"{ROOT}/Alpha/", ROOT, "../../..") == "[[../../../Alpha/summary]]"


def test_an_entry_elsewhere_in_the_vault_links_from_the_vault_root() -> None:
    inside = vault.workdir() / "knowledge" / "research" / "Old"

    assert entry_link(str(inside), ROOT, "../..") == "[[knowledge/research/Old/summary]]"
    assert entry_link("/elsewhere/Old", ROOT, "../..") == "/elsewhere/Old"


def test_an_origin_links_from_the_vault_root() -> None:
    knowledge = vault.research_dir().parent.relative_to(vault.workdir())

    assert origin_link("research/Old") == f"[[{knowledge}/research/Old/summary]]"


@pytest.mark.parametrize("text", [ledger(RESEARCH), merged("", ledger(RESEARCH))])
def test_no_row_breaks_the_table(text: str) -> None:
    for line in text.strip().splitlines():
        assert line.count("|") - line.count("\\|") == 9, line
