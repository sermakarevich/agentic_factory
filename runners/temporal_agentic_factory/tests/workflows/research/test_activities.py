"""The research activities: a missing topic folder or a bad candidates file
fails at once, a good topic folder gets the run's folder, the ledger is
written and merged with an earlier one."""

from pathlib import Path

import pytest
from research.contract import (
    Candidate,
    ResearchRequest,
    Scores,
    SourceOutcome,
    SourceStatus,
    Status,
)
from research.ledger import HEADER, SEPARATOR
from research.run import Research
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

from temporal_agentic_factory.workflows.research.activities import (
    LocateRequest,
    locate_target,
    read_candidates,
    write_ledger,
)


def _request(root: Path) -> LocateRequest:
    request = ResearchRequest(topics=["agents"], focus="What can agents do?", root=str(root))
    return LocateRequest(request=request, run_date="2026-10-09")


async def test_a_missing_topic_folder_is_final_and_names_it(tmp_path: Path) -> None:
    with pytest.raises(ApplicationError) as err:
        await ActivityEnvironment().run(locate_target, _request(tmp_path / "nope"))

    assert err.value.non_retryable and err.value.type == "BadTopic"
    assert f"{tmp_path}/nope" in err.value.message


async def test_a_topic_folder_gets_the_runs_folder_by_date(tmp_path: Path) -> None:
    (tmp_path / "agents").mkdir()

    found = await ActivityEnvironment().run(locate_target, _request(tmp_path / "agents"))

    assert found == str(tmp_path / "agents" / "research" / "2026-10-09")
    assert Path(found).is_dir()


async def test_the_candidates_file_is_read_back(tmp_path: Path) -> None:
    path = tmp_path / "candidates.json"
    path.write_text(
        '{"candidates": [{"url": "u", "title": "t", "kind": "paper", "authors": "a", '
        '"date": "2026-01-01", "venue": "v", "abstract": "x", "status": "candidate"}]}'
    )

    found = await ActivityEnvironment().run(read_candidates, str(path))

    assert [item.title for item in found.candidates] == ["t"]


async def test_a_missing_or_malformed_candidates_file_is_final(tmp_path: Path) -> None:
    broken = tmp_path / "broken.json"
    broken.write_text("{not json")

    for path in (tmp_path / "missing.json", broken):
        with pytest.raises(ApplicationError) as err:
            await ActivityEnvironment().run(read_candidates, str(path))
        assert err.value.non_retryable


def _research(root: Path) -> Research:
    run = root / "research" / "2026-10-09"
    run.mkdir(parents=True)
    return Research(
        request=ResearchRequest(topics=["agents"], focus="Q?", root=str(root)),
        target_dir=str(run),
        candidates=[
            Candidate(
                url="https://example.com/a",
                title="Alpha",
                kind="paper",
                authors="Ada",
                date="2026-01-01",
                venue="arXiv",
                abstract="x",
                status=Status.shortlist,
                scores=Scores(relevance=0.9, kind="survey", authority="unknown"),
            )
        ],
        sources=[
            SourceOutcome(
                key="src-01",
                url="https://example.com/a",
                title="Alpha",
                status=SourceStatus.succeeded,
                path=str(root / "Alpha"),
            )
        ],
    )


async def test_the_ledger_is_written_and_an_earlier_one_kept(tmp_path: Path) -> None:
    research = _research(tmp_path / "agents")
    ledger = Path(research.target_dir) / "sources.md"
    ledger.write_text(
        f"{HEADER}\n{SEPARATOR}\n| 1 | processed | paper | 0.8 | [Kept](https://example.com/kept) "
        "| x | [[../../Kept/summary]] |  |\n"
    )

    path = await ActivityEnvironment().run(write_ledger, research)

    lines = Path(path).read_text().splitlines()
    assert path == str(ledger) and lines[:2] == [HEADER, SEPARATOR]
    assert lines[2].startswith("| 1 | processed | paper | 0.8 | [Kept]")
    assert lines[3] == (
        "| 2 | processed | survey | 0.9 | [Alpha](https://example.com/a) |  | "
        "[[../../Alpha/summary]] |  |"
    )
