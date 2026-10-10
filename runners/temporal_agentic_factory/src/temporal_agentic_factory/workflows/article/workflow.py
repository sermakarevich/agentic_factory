"""The article workflow: a sketch or a topic turned into a researched
article in the knowledge base's media folder. The contract, prompts,
structure checks and grading are the `article` app's; this module orders
them on Temporal, one small function per stage."""

import asyncio
from datetime import timedelta
from pathlib import Path

from pydantic import BaseModel, ValidationError
from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.workflow import ParentClosePolicy

with workflow.unsafe.imports_passed_through():
    from article.contract import (
        ArticleOutcome,
        ArticleRequest,
        ArticleStructure,
        Coder,
        FoundPath,
        Indexed,
        Material,
        MaterialOutcome,
        MaterialStatus,
        PlannedMaterial,
        Section,
        SectionKind,
        SectionMaterials,
        Spend,
        Written,
    )
    from article.grade import graded, judge_questions, judge_state, kept, materials_kept
    from article.prompts.prompt import prompt
    from article.run import Article, linked, planned
    from article.settings.load import settings as article_settings
    from article.settings.model import CoderSettings
    from article.structure import structure_problems
    from factory_settings.vault import workdir
    from temporalio.exceptions import (
        ActivityError,
        ApplicationError,
        ChildWorkflowError,
        is_cancelled_exception,
    )

    from agentic_factory.job.contract import Job
    from agentic_factory.job.outcome import JobOutcome
    from agentic_factory.step.judge.contract import Judgment
    from distill.contract import DistillRequest
    from temporal_agentic_factory.settings.load import settings
    from temporal_agentic_factory.workflows.article.activities import (
        list_topics,
        locate_article,
        read_materials,
    )
    from temporal_agentic_factory.workflows.distill.name import source_name
    from temporal_agentic_factory.workflows.distill.workflow import DistillWorkflow, distill_job
    from temporal_agentic_factory.workflows.job import search_attributes
    from temporal_agentic_factory.workflows.job.child import (
        child_id,
        run_job_with_structured_output,
    )
    from temporal_agentic_factory.workflows.judge.workflow import run_judgment
    from temporal_agentic_factory.workflows.progress import log
    from temporal_agentic_factory.workflows.research.workflow import plain_answer


@workflow.defn(name="write_article")
class ArticleWorkflow:
    """One sketch or topic, written up as an article by jobs in the
    knowledge-base repo: structured (one section per topic of the sketch,
    the author's notes kept, the topic an existing folder or a new one it
    describes and the workflow creates),
    located, every section but the pointers
    researched at once, every material graded by the judge, the best
    distilled (or linked when the knowledge base holds them), indexed, then
    written. Fails where
    the chain cannot go on (a structure that cannot be researched, a bad
    topic, a folder in use, a links or write job that failed for good); a
    research job that failed is a section with no materials, a dead child
    distill run a skipped row. Every job is named (`structure`,
    `research/01`, `links`, `write`) for the UI and the status line."""

    @workflow.run
    async def run(self, request: ArticleRequest) -> ArticleOutcome:
        article = await structured(await with_topics(Article(request=request)))
        article = await located(article)
        found = await researched(article)
        article = await graded_materials(article, found)
        article = await distilled(article)
        indexed, article = await linked_index(article)
        written, article = await written_article(article)
        log(f"done: {written.article_path}")
        return article.outcome(indexed, written)


def role_job(name: str, text: str, coder: Coder, limits: CoderSettings) -> Job:
    """An article job in the knowledge-base repo, on the role's coder with its limits."""
    return Job(
        name=name,
        prompt=text,
        workdir=str(workdir()),
        provider=coder.provider,
        model=coder.model,
        timeout_sec=limits.timeout_sec,
        stall_sec=limits.stall_sec,
    )


async def with_topics(article: Article) -> Article:
    """The research_topics folders that exist, for the structure job to pick
    from (or to see that the author's topic is new and describe it)."""
    cfg = settings.article_locate_activity
    topics: list[str] = await workflow.execute_activity(
        list_topics,
        article.request.root,
        start_to_close_timeout=timedelta(seconds=cfg.timeout_sec),
        retry_policy=RetryPolicy(maximum_attempts=cfg.max_attempts),
        summary="topics",
    )
    return article.model_copy(update={"topics": topics})


async def structured(article: Article) -> Article:
    """The structure job states the outline; one that cannot be researched
    (or names a new topic without describing it) stops the run before any
    folder is made."""
    log("structuring the article")
    job = role_job(
        "structure",
        prompt("structure", article),
        article.request.structurer,
        article_settings.structurer,
    )
    structure, spend = await stated(job, ArticleStructure)
    if article.request.topic:
        structure = structure.model_copy(update={"topic": article.request.topic})
    problems = structure_problems(structure, article.topics)
    if problems:
        raise ApplicationError(
            f"the structure cannot be researched: {'; '.join(problems)}",
            type="BadStructure",
            non_retryable=True,
        )
    return article.structured(structure, spend)


async def located(article: Article) -> Article:
    """The topic folder made when it is new, the topic checked and the
    article's folder made: the files start here."""
    if article.topics and article.topic not in article.topics:
        log(f"creating topic {article.topic}")
    log(f"locating {article.folder}")
    cfg = settings.article_locate_activity
    await workflow.execute_activity(
        locate_article,
        article,
        start_to_close_timeout=timedelta(seconds=cfg.timeout_sec),
        retry_policy=RetryPolicy(maximum_attempts=cfg.max_attempts),
        summary=article.folder.name,
    )
    return article


async def researched(article: Article) -> list[tuple[SectionMaterials, Spend]]:
    """One research job per section, all at once (the provider limits queue
    them); the status line counts them in as they finish. A pointer section
    (a summary of an article the KB has) is not researched."""
    sections = [item for item in article.structure.sections if item.kind != SectionKind.pointer]
    ended: list[str] = []

    def progress() -> str:
        running = ", ".join(item.nn for item in sections if item.nn not in ended)
        return f"research: {len(ended)} of {len(sections)} sections; running: {running or 'none'}"

    async def one(section: Section) -> tuple[SectionMaterials, Spend]:
        found = await section_researched(article, section)
        ended.append(section.nn)
        log(progress())
        return found

    log(progress())
    return list(await asyncio.gather(*(one(section) for section in sections)))


async def section_researched(article: Article, section: Section) -> tuple[SectionMaterials, Spend]:
    """A section's research job states its materials file; the file is read
    back. A job or file that failed is a section with no materials."""
    job = role_job(
        f"research/{section.nn}",
        prompt("research", article, section=section),
        article.request.researcher,
        article_settings.researcher,
    )
    try:
        found_path, spend = await stated(job, FoundPath)
    except ApplicationError:
        return SectionMaterials(nn=section.nn, materials=[]), Spend(jobs=1, unknown=1)
    cfg = settings.article_materials_activity
    try:
        found = await workflow.execute_activity(
            read_materials,
            found_path.materials_path,
            start_to_close_timeout=timedelta(seconds=cfg.timeout_sec),
            retry_policy=RetryPolicy(maximum_attempts=cfg.max_attempts),
            summary=f"{section.nn}_{section.slug}",
        )
    except ActivityError:
        return SectionMaterials(nn=section.nn, materials=[]), spend
    return SectionMaterials(nn=section.nn, materials=found.materials), spend


async def graded_materials(
    article: Article, found: list[tuple[SectionMaterials, Spend]]
) -> Article:
    """Every material judged for its section, all at once, then the best of
    each section kept: the request's count for a research section, fewer for
    an explain section whose text the author already wrote."""
    log(f"grading {sum(len(item.materials) for item, _ in found)} materials")
    by_nn = {section.nn: section for section in article.structure.sections}
    grades = await asyncio.gather(
        *(
            asyncio.gather(*(judged(material, by_nn[item.nn]) for material in item.materials))
            for item, _ in found
        )
    )
    cfg = article_settings.article
    per_research = article.request.materials_per_section
    kept_sections = [
        SectionMaterials(
            nn=item.nn,
            materials=kept(
                list(section_grades),
                materials_kept(by_nn[item.nn], per_research, cfg.materials_per_explain),
                cfg.min_relevance,
            ),
        )
        for (item, _), section_grades in zip(found, grades, strict=True)
    ]
    spend = sum((item for _, item in found), article.spend)
    return article.model_copy(update={"kept": kept_sections, "spend": spend})


async def judged(material: Material, section: Section) -> Material:
    """The material with the judge's answers about it as its grade; a
    judgment that failed for good grades it irrelevant."""
    judgment = Judgment.model_validate(
        {"state": judge_state(material, section), "questions": judge_questions(section)}
    )
    try:
        result = await run_judgment(judgment)
    except ActivityError:
        return material.model_copy(update={"relevance": 0.0, "authority": "unknown"})
    return graded(material, {name: plain_answer(answer) for name, answer in result.answers.items()})


async def distilled(article: Article) -> Article:
    """Every kept material named once: a KB entry linked in place, a web one
    distilled by a child run, at most `sources_at_once` running."""
    materials = planned(article.kept)
    web = [item for item in materials if not item.origin]
    log(f"distilling {len(web)} sources, linking {len(materials) - len(web)} KB entries")
    slots = asyncio.Semaphore(settings.article_workflow.sources_at_once)

    async def with_slot(material: PlannedMaterial) -> MaterialOutcome:
        if material.origin:
            return linked(material)
        async with slots:
            return await distill_one(article, material)

    outcomes = await asyncio.gather(*(with_slot(item) for item in materials))
    return article.model_copy(update={"materials": list(outcomes)})


async def distill_one(article: Article, material: PlannedMaterial) -> MaterialOutcome:
    """One child distill run filed under the article's topic, named by its
    url tail in the UI. A run that failed is a skipped row with its reason,
    never a failed workflow; a cancelled one is raised."""
    log(f"distilling {material.key}: {material.title}")
    row = {
        "key": material.key,
        "sections": material.sections,
        "url": material.url,
        "title": material.title,
    }
    try:
        filed = await workflow.execute_child_workflow(
            DistillWorkflow.run,
            DistillRequest(
                url=material.url,
                research_target=f"article {article.folder.name}",
                root=str(Path(article.request.root) / article.topic),
            ),
            id=child_id(material.key),
            static_summary=f"{material.key}: {material.title}",
            search_attributes=search_attributes.at_start(
                distill_job("", ""), source_name(material.url)
            ),
            parent_close_policy=ParentClosePolicy.REQUEST_CANCEL,
        )
    except ChildWorkflowError as error:
        if is_cancelled_exception(error):
            raise
        reason = error.cause.message if isinstance(error.cause, ApplicationError) else str(error)
        return MaterialOutcome(**row, status=MaterialStatus.skipped, reason=reason)
    return MaterialOutcome(**row, status=MaterialStatus.distilled, path=filed.path)


async def linked_index(article: Article) -> tuple[Indexed, Article]:
    """The links job writes index.md: every material under its section."""
    log("linking the materials")
    job = role_job(
        "links",
        prompt("links", article, materials=article.materials),
        article.request.linker,
        article_settings.linker,
    )
    indexed, spend = await stated(job, Indexed)
    return indexed, article.model_copy(update={"spend": article.spend + spend})


async def written_article(article: Article) -> tuple[Written, Article]:
    """The write job writes article.md by the KB rules and indexes it."""
    log("writing the article")
    job = role_job(
        "write", prompt("write", article), article.request.writer, article_settings.writer
    )
    written, spend = await stated(job, Written)
    return written, article.model_copy(update={"spend": article.spend + spend})


async def stated[Output: BaseModel](job: Job, output: type[Output]) -> tuple[Output, Spend]:
    """The job run, what it stated as the `output` model, and what it cost.
    A statement that does not fit the model is the job's typed failure."""
    done = await run_job_with_structured_output(job, output.model_json_schema())
    try:
        stated_output = output.model_validate(done.output)
    except ValidationError as error:
        raise ApplicationError(
            f"{job.name}: {error}", type="StructuredOutputInvalid", non_retryable=True
        ) from error
    return stated_output, spend_of(done)


def spend_of(outcome: JobOutcome) -> Spend:
    """One job's cost and tokens as the app counts them; unknown when it has none."""
    result = outcome.result
    if result is None:
        return Spend(jobs=1, unknown=1)
    return Spend(
        cost_usd=result.cost_usd,
        input_tokens=result.tokens.input,
        output_tokens=result.tokens.output,
        jobs=1,
        unknown=0 if result.usage_known else 1,
    )
