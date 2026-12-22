"""The decision_tree workflow, run to a result or to its failure: every job
and llm call is faked, scripted by `World`, and the save activities call
the app's real report and worker functions on a temp folder, so the tests read as the
story of one run and nothing touches a real model."""

import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from decision_tree.contract import DecisionTreeOutcome, DecisionTreeRequest
from decision_tree.forest import Forest
from decision_tree.report import save_answers as save_answers_file
from decision_tree.report import save_report as save_report_file
from decision_tree.worker import save_worker as save_worker_file
from temporalio import activity
from temporalio.client import WorkflowFailureError
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment

from agentic_factory.job.coders.catalog import harness_for
from agentic_factory.job.contract import Job, JobResult
from agentic_factory.job.outcome import JobOutcome
from agentic_factory.job.report.contract import JobReport, Verdict
from agentic_factory.job.submission.ask import AskedJob, asked_job
from agentic_factory.job.submission.schema import submission_schema
from agentic_factory.job.submission.submit import Submitted
from agentic_factory.step.llm.contract import LlmCall, LlmResult
from agentic_factory.tokens import Tokens
from temporal_agentic_factory.workflows.decision_tree.activities import SaveWorkerRequest
from temporal_agentic_factory.workflows.decision_tree.workflow import DecisionTreeWorkflow
from temporal_agentic_factory.workflows.job import search_attributes
from temporal_agentic_factory.workflows.job.execute import TryResult
from temporal_agentic_factory.workflows.job.submission import SubmissionRequest
from temporal_agentic_factory.workflows.job.workflow import JobWorkflow
from tests.workers import running

REPORT = JobReport(task="t", done=["the output"], not_done=[], problems=[], verdict=Verdict.DONE)


def item(title: str) -> dict[str, str]:
    return {"title": title, "detail": f"detail of {title}", "where": f"{title}.py:1"}


def vote(item_id: str, keep: bool) -> dict[str, Any]:
    return {
        "item": item_id,
        "keep": keep,
        "why": "easy_to_miss" if keep else "wrong",
        "reason": "checked it",
    }


@dataclass
class World:
    """What the fakes do in one test; each field's default is the happy path."""

    tree_items: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    failed_jobs: set[str] = field(default_factory=set)
    checker_votes: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    wordings_output: dict[str, Any] = field(
        default_factory=lambda: {"wordings": ["Find the bugs, reworded"]}
    )
    groupings: list[dict[str, Any]] = field(default_factory=list)
    jobs: list[Job] = field(default_factory=list)
    llm_calls: list[LlmCall] = field(default_factory=list)
    schemas: dict[str, Any] = field(default_factory=dict)


world = World()


@activity.defn(name="create_session")
async def fake_session(job: Job) -> str:
    return f"session:{job.name}"


@activity.defn(name="execute_job")
async def fake_job(job: Job) -> TryResult:
    world.jobs.append(job)
    if job.name in world.failed_jobs:
        raise ApplicationError("boom", type="FakeBoom", non_retryable=True)
    result = JobResult(
        session_id=job.session_id, cost_usd=0.1, tokens=Tokens(input=10, output=5), usage_known=True
    )
    return TryResult(result=result, runner="r1")


@activity.defn(name="record_job")
async def fake_record(outcome: JobOutcome) -> None:
    return None


@activity.defn(name="ask_for_submission")
async def fake_ask(request: SubmissionRequest) -> AskedJob:
    job = request.job
    world.schemas[job.session_id] = request.output_schema
    return asked_job(job, submission_schema(request.output_schema), "af", harness_for(job.provider))


@activity.defn(name="read_submission")
async def fake_read(session_id: str) -> Submitted:
    name = next(job.name for job in reversed(world.jobs) if job.session_id == session_id)
    return Submitted(report=REPORT, output=fake_output(name))


def fake_output(name: str) -> dict[str, Any]:
    if name.startswith("tree/"):
        return {"items": world.tree_items.get(name, [])}
    if name.startswith("check/"):
        label = name.removeprefix("check/")
        return {"votes": world.checker_votes.get(label, [])}
    raise AssertionError(f"no fake output for {name}")


@activity.defn(name="llm")
async def fake_llm(call: LlmCall) -> LlmResult:
    world.llm_calls.append(call)
    props = (call.output_schema or {}).get("properties", {})
    if "wordings" in props:
        return LlmResult(
            output=world.wordings_output,
            model="fake",
            tokens=Tokens(input=3, output=2),
            cost_usd=0.01,
        )
    if "groups" in props:
        return LlmResult(
            output=world.groupings.pop(0),
            model="fake",
            tokens=Tokens(input=4, output=2),
            cost_usd=0.02,
        )
    raise AssertionError(f"no fake llm output for {sorted(props)}")


@activity.defn(name="save_worker")
async def fake_save_worker(request: SaveWorkerRequest) -> str:
    return save_worker_file(request.output_dir, request.record)


@activity.defn(name="save_answers")
async def fake_save_answers(forest: Forest) -> str:
    return save_answers_file(forest)


@activity.defn(name="save_report")
async def fake_save_report(forest: Forest) -> DecisionTreeOutcome:
    return save_report_file(forest)


ACTIVITIES = [
    fake_session,
    fake_record,
    fake_ask,
    fake_read,
    fake_llm,
    fake_save_worker,
    fake_save_answers,
    fake_save_report,
]


def _request(tmp_path: Path, **overrides: Any) -> DecisionTreeRequest:
    fields: dict[str, Any] = {
        "prompt": "Find the bugs",
        "models": ["claude:alpha", "claude:beta"],
        "variations": 1,
        "executions": 1,
        "workdir": str(tmp_path / "work"),
        "output_dir": str(tmp_path / "out"),
    }
    fields.update(overrides)
    return DecisionTreeRequest.model_validate(fields)


async def _run(
    tmp_path: Path, request: DecisionTreeRequest, **scripted: Any
) -> DecisionTreeOutcome:
    vars(world).update(vars(World(**scripted)))
    (tmp_path / "work").mkdir(parents=True, exist_ok=True)
    env = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    async with env:
        await search_attributes.add(
            env.client, "default", [key.name for key in search_attributes.KEYS]
        )
        queue = f"test-{uuid.uuid4()}"
        async with running(
            env.client, queue, [DecisionTreeWorkflow, JobWorkflow], ACTIVITIES, fake_job
        ):
            return await env.client.execute_workflow(
                DecisionTreeWorkflow.run,
                request,
                id=f"decision-tree-{uuid.uuid4().hex[:8]}",
                task_queue=queue,
            )


async def _failure(
    tmp_path: Path, request: DecisionTreeRequest, **scripted: Any
) -> ApplicationError:
    with pytest.raises(WorkflowFailureError) as raised:
        await _run(tmp_path, request, **scripted)
    cause = raised.value.cause
    assert isinstance(cause, ApplicationError)
    return cause


def names() -> list[str]:
    return [job.name for job in world.jobs]


def result_json(tmp_path: Path) -> dict[str, Any]:
    return json.loads((tmp_path / "out" / "result.json").read_text(encoding="utf-8"))


def worker_record(tmp_path: Path, stem: str) -> dict[str, Any]:
    return json.loads((tmp_path / "out" / "workers" / f"{stem}.json").read_text(encoding="utf-8"))


def worker_stems(tmp_path: Path, suffix: str) -> list[str]:
    return sorted(path.stem for path in (tmp_path / "out" / "workers").glob(f"*.{suffix}"))


def groupings_for(groups: list[tuple[str, list[str]]]) -> list[dict[str, Any]]:
    return [{"groups": [{"title": title, "members": members} for title, members in groups]}]


async def test_the_whole_path_keeps_drops_and_disputes_rare_items(tmp_path: Path) -> None:
    common = item("Common bug")
    kept = item("Kept rare")
    dropped = item("Dropped rare")
    disputed = item("Disputed rare")
    tree_items = {
        "tree/alpha/w1/e1": [common, kept],
        "tree/alpha/w1/e2": [common],
        "tree/alpha/w2/e1": [common, dropped],
        "tree/alpha/w2/e2": [common],
        "tree/beta/w1/e1": [common, disputed],
        "tree/beta/w1/e2": [common],
        "tree/beta/w2/e1": [common],
        "tree/beta/w2/e2": [common],
    }
    result = await _run(
        tmp_path,
        _request(tmp_path, variations=2, executions=2),
        tree_items=tree_items,
        groupings=groupings_for(
            [
                ("Common bug", ["f1", "f3", "f4", "f6", "f7", "f9", "f10", "f11"]),
                ("Kept rare", ["f2"]),
                ("Dropped rare", ["f5"]),
                ("Disputed rare", ["f8"]),
            ]
        ),
        checker_votes={
            "alpha": [vote("I02", True), vote("I03", False), vote("I04", True)],
            "beta": [vote("I02", True), vote("I03", False), vote("I04", False)],
        },
    )

    assert (result.trees, result.failed_trees) == (8, 0)
    assert result.decisions == {"common": 1, "kept": 1, "disputed": 1, "dropped": 1}
    assert sorted(names()) == sorted([*tree_items, "check/alpha", "check/beta"])
    saved = result_json(tmp_path)
    assert [entry["decision"] for entry in saved["items"]] == [
        "common",
        "kept",
        "dropped",
        "disputed",
    ]
    assert saved["wordings"] == ["Find the bugs", "Find the bugs, reworded"]
    # every worker of the run kept its record: the rephraser, all 8 trees,
    # the one merge attempt and both checkers, one json and one md each
    expected_workers = [
        "rephrase",
        *[
            f"tree-{label}-w{wording}-e{execution}"
            for label in ("alpha", "beta")
            for wording in (1, 2)
            for execution in (1, 2)
        ],
        "merge-1",
        "check-alpha",
        "check-beta",
    ]
    assert worker_stems(tmp_path, "json") == sorted(expected_workers)
    assert worker_stems(tmp_path, "md") == sorted(expected_workers)
    tree = worker_record(tmp_path, "tree-alpha-w1-e1")
    assert "<task>\nFind the bugs\n</task>" in tree["prompt"]
    assert tree["output"] == {"items": [common, kept]}
    assert tree["report"]["verdict"] == "done"
    assert tree["report"]["done"] == ["the output"]
    assert tree["session_id"] == "session:tree/alpha/w1/e1"
    assert tree["failure"] == ""
    assert (tmp_path / "out" / "workers" / "tree-alpha-w1-e1.md").is_file()
    checker = worker_record(tmp_path, "check-alpha")
    assert checker["output"] == {
        "votes": [vote("I02", True), vote("I03", False), vote("I04", True)]
    }
    assert checker["session_id"] == "session:check/alpha"


async def test_one_failed_tree_is_not_fatal(tmp_path: Path) -> None:
    result = await _run(
        tmp_path,
        _request(tmp_path, models=["claude:alpha"], executions=2),
        tree_items={"tree/alpha/w1/e1": [item("A bug")]},
        failed_jobs={"tree/alpha/w1/e2"},
        groupings=groupings_for([("A bug", ["f1"])]),
    )

    assert (result.trees, result.failed_trees) == (2, 1)
    assert result.decisions["common"] == 1
    failed = worker_record(tmp_path, "tree-alpha-w1-e2")
    assert "FakeBoom: boom" in failed["failure"]
    assert failed["output"] is None
    assert failed["report"] is None
    assert failed["session_id"] == ""
    failed_md = (tmp_path / "out" / "workers" / "tree-alpha-w1-e2.md").read_text(encoding="utf-8")
    assert "- status:" in failed_md and "FakeBoom: boom" in failed_md


async def test_all_trees_failed_stops_with_no_answers(tmp_path: Path) -> None:
    cause = await _failure(
        tmp_path,
        _request(tmp_path, models=["claude:alpha"], executions=2),
        failed_jobs={"tree/alpha/w1/e1", "tree/alpha/w1/e2"},
        groupings=groupings_for([("A bug", ["f1"])]),
    )

    assert cause.type == "NoAnswers"
    assert "tree/alpha/w1/e1" in cause.message and "FakeBoom" in cause.message
    assert (tmp_path / "out" / "answers.json").is_file()
    # the failed trees' records are still there, with their failures
    assert worker_stems(tmp_path, "json") == ["tree-alpha-w1-e1", "tree-alpha-w1-e2"]
    assert worker_stems(tmp_path, "md") == ["tree-alpha-w1-e1", "tree-alpha-w1-e2"]
    assert "FakeBoom: boom" in worker_record(tmp_path, "tree-alpha-w1-e1")["failure"]
    assert "FakeBoom: boom" in worker_record(tmp_path, "tree-alpha-w1-e2")["failure"]


async def test_a_missing_finding_is_asked_again_with_the_problem(tmp_path: Path) -> None:
    await _run(
        tmp_path,
        _request(tmp_path, models=["claude:alpha"], executions=2),
        tree_items={
            "tree/alpha/w1/e1": [item("A bug")],
            "tree/alpha/w1/e2": [item("A bug")],
        },
        groupings=[
            *groupings_for([("A bug", ["f1"])]),
            *groupings_for([("A bug", ["f1", "f2"])]),
        ],
    )

    merges = [
        call
        for call in world.llm_calls
        if "groups" in (call.output_schema or {}).get("properties", {})
    ]
    assert len(merges) == 2
    assert "f2 is missing from every group" in merges[1].prompt
    # each merge attempt kept its own record, with its raw grouping
    first = worker_record(tmp_path, "merge-1")
    second = worker_record(tmp_path, "merge-2")
    assert first["output"] == {"groups": [{"title": "A bug", "members": ["f1"]}]}
    assert "f2 is missing from every group" in first["failure"]
    assert second["output"] == {"groups": [{"title": "A bug", "members": ["f1", "f2"]}]}
    assert second["failure"] == ""
    assert "f2 is missing from every group" in second["prompt"]


async def test_a_still_bad_grouping_is_repaired_after_the_last_try(tmp_path: Path) -> None:
    result = await _run(
        tmp_path,
        _request(tmp_path, models=["claude:alpha"], executions=2),
        tree_items={
            "tree/alpha/w1/e1": [item("A bug")],
            "tree/alpha/w1/e2": [item("Second bug")],
        },
        groupings=groupings_for([("A bug", ["f1"])]) * 2,
    )

    saved = result_json(tmp_path)
    assert [entry["title"] for entry in saved["items"]] == ["A bug", "Second bug"]
    assert any("Gave missing finding f2" in repair for repair in saved["repairs"])
    assert result.decisions["common"] == 2


async def test_no_rare_items_means_no_checker_jobs(tmp_path: Path) -> None:
    await _run(
        tmp_path,
        _request(tmp_path, models=["claude:alpha"], executions=2),
        tree_items={
            "tree/alpha/w1/e1": [item("A bug")],
            "tree/alpha/w1/e2": [item("A bug")],
        },
        groupings=groupings_for([("A bug", ["f1", "f2"])]),
    )

    assert not any(name.startswith("check/") for name in names())


async def test_one_variation_needs_no_rephrase_call(tmp_path: Path) -> None:
    await _run(
        tmp_path,
        _request(tmp_path, models=["claude:alpha"], executions=2, variations=1),
        tree_items={
            "tree/alpha/w1/e1": [item("A bug")],
            "tree/alpha/w1/e2": [item("A bug")],
        },
        groupings=groupings_for([("A bug", ["f1", "f2"])]),
    )

    rephrases = [
        call
        for call in world.llm_calls
        if "wordings" in (call.output_schema or {}).get("properties", {})
    ]
    assert rephrases == []


async def test_a_failed_checker_casts_no_vote(tmp_path: Path) -> None:
    result = await _run(
        tmp_path,
        _request(tmp_path),
        tree_items={
            "tree/alpha/w1/e1": [item("Common bug"), item("Rare bug")],
            "tree/beta/w1/e1": [item("Common bug")],
        },
        groupings=groupings_for([("Common bug", ["f1", "f3"]), ("Rare bug", ["f2"])]),
        checker_votes={"alpha": [vote("I02", True)], "beta": [vote("I02", False)]},
        failed_jobs={"check/beta"},
    )

    assert "check/beta" in names()
    saved = result_json(tmp_path)
    rare = next(entry for entry in saved["items"] if entry["title"] == "Rare bug")
    assert rare["decision"] == "kept"
    assert [entry["model"] for entry in rare["votes"]] == ["alpha"]
    beta = next(entry for entry in saved["checkers"] if entry["model"] == "beta")
    assert beta["failure"]
    assert result.decisions["kept"] == 1
