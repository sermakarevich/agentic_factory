"""The article workflow, run to a result: one sketch through the structure,
two research jobs (none for the pointer section), the judge, a KB entry
linked, two child distill runs (one filed, one dead), the links and the
write job; and a structure that cannot be researched stopping the run."""

import sys
import uuid
from typing import Any

import pytest
from article.contract import (
    ArticleRequest,
    ArticleStructure,
    Found,
    Material,
    MaterialStatus,
    Section,
    SectionKind,
)
from article.run import Article
from article.settings.load import settings as article_settings
from factory_settings.vault import workdir
from temporalio import activity, workflow
from temporalio.client import WorkflowFailureError
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment

from agentic_factory.job.contract import Job, JobResult
from agentic_factory.job.outcome import JobOutcome
from agentic_factory.job.submission.contract import Schema
from agentic_factory.step.judge.answer import ChoiceAnswer, ScoreAnswer
from agentic_factory.step.judge.contract import Judgment, JudgmentResult
from distill.contract import DistillRequest, EntryPlan, EntryType, FetchedSource
from temporal_agentic_factory.workflows.article.workflow import ArticleWorkflow
from temporal_agentic_factory.workflows.distill.workflow import DistilledEntry
from temporal_agentic_factory.workflows.job import search_attributes
from temporal_agentic_factory.workflows.job.execute import TryResult
from temporal_agentic_factory.workflows.job.workflow import JobWorkflow
from tests.workers import running
from tests.workflows.job.submitted import submitted_by

FOLDER = "/kb/knowledge/media/2026-10-04-evals"
INDEX_PATH = f"{FOLDER}/index.md"
ARTICLE_PATH = f"{FOLDER}/article.md"
DEAD_REASON = "source unreachable: 404"
FILED_PATH = "/kb/research_topics/agents/Alpha"
KB_ORIGIN = "knowledge/research_topics/agents/Old"

GOOD = ArticleStructure(
    name="evals",
    title="How do you eval agents?",
    reader="Engineers shipping agents.",
    topic="agents",
    sections=[
        Section(nn="01", slug="why", title="Why", question="Why eval?", points=["p"]),
        Section(nn="02", slug="how", title="How", question="How?", points=["p"], parent="01"),
        Section(
            nn="03",
            slug="see_also",
            title="See also",
            kind=SectionKind.pointer,
            question="Where is the full story?",
            points=[],
            notes="Short summary of the evals article, I will insert the link.",
        ),
    ],
    notes_to_author=["03: the evals article is at knowledge/media/2026-10-03-evals"],
)
BAD = GOOD.model_copy(update={"sections": []})
structure = GOOD  # what the structure job states in the running test


def _material(title: str, origin: str = "") -> Material:
    return Material(
        url=f"https://example.com/{title.lower()}",
        title=title,
        kind="kb" if origin else "paper",
        abstract=f"About {title}.",
        origin=origin,
    )


FOUND = Found(
    materials=[
        _material("Alpha"),
        _material("Dead"),
        _material("Old", KB_ORIGIN),
        _material("Weak"),
    ]
)

jobs: list[Job] = []
located: list[Article] = []
distilled: dict[str, DistillRequest] = {}  # child distill url -> its request


@activity.defn(name="list_topics")
async def fake_topics(root: str) -> list[str]:
    return ["agents", "evals"]


@activity.defn(name="locate_article")
async def fake_locate(article: Article) -> str:
    located.append(article)
    return str(article.folder)


@activity.defn(name="read_materials")
async def fake_materials(path: str) -> Found:
    return FOUND


@activity.defn(name="judge")
async def fake_judge(judgment: Judgment) -> JudgmentResult:
    """Every material is central but Weak, which is irrelevant."""
    state = judgment.state
    material = state.get("material", {}) if isinstance(state, dict) else {}
    level = 0.0 if material.get("title") == "Weak" else 3.0
    return JudgmentResult(
        answers={
            "relevance": ScoreAnswer(
                score=level,
                confidence=0.9,
                probabilities={0: 0.0, 1: 0.0, 2: 0.1, 3: 0.9},
                legend={0: "irrelevant", 1: "tangential", 2: "relevant", 3: "central"},
            ),
            "authority": ChoiceAnswer(
                choice="established-blog",
                confidence=0.7,
                probabilities={"established-blog": 0.7, "unknown": 0.3},
            ),
        },
        model="jev-stub",
    )


@activity.defn(name="create_session")
async def fake_session(job: Job) -> str:
    return f"s{len(jobs)}"


@activity.defn(name="execute_job")
async def fake_job(job: Job) -> TryResult:
    jobs.append(job)
    return TryResult(result=JobResult(session_id=job.session_id, cost_usd=0.1), runner="r1")


@activity.defn(name="record_job")
async def fake_record(outcome: JobOutcome) -> None:
    return None


def fake_output(session_id: str, schema: Schema) -> dict[str, Any]:
    """The structure, a materials path, the index or the article, by the schema asked for."""
    props = schema["properties"]
    if "sections" in props:
        return structure.model_dump()
    if "materials_path" in props:
        return {"materials_path": f"{FOLDER}/research/01_why.json"}
    if "index_path" in props:
        return {"index_path": INDEX_PATH}
    if "article_path" in props:
        return {"article_path": ARTICLE_PATH, "words": 4200}
    raise AssertionError(f"no fake output for {sorted(props)}")


@workflow.defn(name="distill", sandboxed=False)
class FakeDistillWorkflow:
    """A child distill run: files every source but the dead one. Unsandboxed:
    it lives in the test module, which the sandbox cannot re-import."""

    @workflow.run
    async def run(self, request: DistillRequest) -> DistilledEntry:
        distilled[request.url] = request
        if "dead" in request.url:
            raise ApplicationError(DEAD_REASON, type="SourceError", non_retryable=True)
        return DistilledEntry(
            path=FILED_PATH,
            plan=EntryPlan(
                research_dir=FILED_PATH, slug="Alpha", title="Alpha", type=EntryType.article
            ),
            fetched=FetchedSource(
                work_dir="/tmp/fetch",
                source_md="/tmp/fetch/source.md",
                title="Alpha",
                kind="article",
                type=EntryType.article,
                fetched_at="2026-10-04T00:00:00+00:00",
                chunks=[],
            ),
        )


async def _run(request: ArticleRequest):  # type: ignore[no-untyped-def]
    jobs.clear()
    located.clear()
    distilled.clear()
    env = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    async with env:
        await search_attributes.add(
            env.client, "default", [key.name for key in search_attributes.KEYS]
        )
        queue = f"test-{uuid.uuid4()}"
        async with running(
            env.client,
            queue,
            [ArticleWorkflow, FakeDistillWorkflow, JobWorkflow],
            [
                fake_topics,
                fake_locate,
                fake_materials,
                fake_judge,
                fake_session,
                fake_record,
                *submitted_by(fake_output),
            ],
            fake_job,
        ):
            handle = await env.client.start_workflow(
                ArticleWorkflow.run, request, id=f"article-{uuid.uuid4()}", task_queue=queue
            )
            return await handle.result()


def _request() -> ArticleRequest:
    return ArticleRequest(
        sketch="# Evals\n- why\n  - how",
        date="2026-10-04",
        media="/kb/knowledge/media",
        root="/kb/research_topics",
    )


async def test_the_article_lands_with_its_index_and_materials() -> None:
    result = await _run(_request())

    assert (result.folder, result.index_path, result.article_path) == (
        FOLDER,
        INDEX_PATH,
        ARTICLE_PATH,
    )
    assert result.words == 4200 and result.structure == GOOD
    assert result.spend.jobs == 5
    assert located[0].topic == "agents"
    assert result.notes_to_author == GOOD.notes_to_author and result.added_sections == []


async def test_the_best_materials_are_linked_distilled_or_skipped_once() -> None:
    result = await _run(_request())

    rows = [(item.key, item.title, item.sections, item.status) for item in result.materials]
    assert rows == [
        ("kb-01", "Old", ["01", "02"], MaterialStatus.linked),
        ("src-01", "Alpha", ["01", "02"], MaterialStatus.distilled),
        ("src-02", "Dead", ["01", "02"], MaterialStatus.skipped),
    ]
    kb, alpha, dead = result.materials
    assert kb.path == str(workdir() / KB_ORIGIN)
    assert alpha.path == FILED_PATH
    assert dead.reason == DEAD_REASON


async def test_every_child_distill_lands_in_the_articles_topic_folder() -> None:
    await _run(_request())

    assert sorted(distilled) == ["https://example.com/alpha", "https://example.com/dead"]
    assert {item.root for item in distilled.values()} == {"/kb/research_topics/agents"}
    assert {item.topic for item in distilled.values()} == {"agents"}


async def test_every_job_runs_in_the_story_order_on_its_role() -> None:
    await _run(_request())

    names = [job.name for job in jobs]
    assert names[0] == "structure" and names[-2:] == ["links", "write"]
    assert sorted(names[1:3]) == ["research/01", "research/02"]  # no job for the pointer, 03
    assert len(names) == 5
    # Each job runs on its role's coder, whatever this machine overrides that to
    # (settings.local.toml is the sanctioned way to change it per machine).
    by_name = {job.name: (job.provider, job.model) for job in jobs}
    assert by_name["structure"] == (
        article_settings.structurer.provider,
        article_settings.structurer.model,
    )
    assert by_name["research/01"] == (
        article_settings.researcher.provider,
        article_settings.researcher.model,
    )
    assert by_name["links"][0] == article_settings.linker.provider
    assert by_name["write"] == (
        article_settings.writer.provider,
        article_settings.writer.model,
    )


async def test_a_structure_that_cannot_be_researched_stops_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys.modules[__name__], "structure", BAD)

    with pytest.raises(WorkflowFailureError) as err:
        await _run(_request())

    assert isinstance(err.value.cause, ApplicationError)
    assert err.value.cause.type == "BadStructure"
    assert located == [] and [job.name for job in jobs] == ["structure"]


async def test_an_authors_new_topic_is_created_not_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        sys.modules[__name__],
        "structure",
        GOOD.model_copy(update={"topic": "ai_cost", "topic_desc": "Cutting the cost of AI."}),
    )

    result = await _run(_request().model_copy(update={"topic": "ai_cost"}))

    assert located[0].topic == "ai_cost"
    assert located[0].structure.topic_desc == "Cutting the cost of AI."
    assert result.structure.topic == "ai_cost"


async def test_a_new_topic_without_a_description_stops_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        sys.modules[__name__], "structure", GOOD.model_copy(update={"topic": "ai_cost"})
    )

    with pytest.raises(WorkflowFailureError) as err:
        await _run(_request())

    assert isinstance(err.value.cause, ApplicationError)
    assert err.value.cause.type == "BadStructure"
    assert "'ai_cost' is no research_topics folder" in str(err.value.cause)
    assert located == []
