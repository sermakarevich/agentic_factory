"""The decision_tree workflow: one list-type task asked many times under
small variations, its items merged and counted. The contract, prompts,
merge checks, counts, votes and reports are the `decision_tree` app's;
this module orders them on Temporal, one small function per stage."""

import asyncio
from datetime import timedelta
from pathlib import Path

from pydantic import ValidationError
from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from decision_tree.contract import (
        Answer,
        Checker,
        DecisionTreeOutcome,
        DecisionTreeRequest,
        Grouping,
        Items,
        Model,
        Spend,
        Tree,
        Votes,
        Wordings,
        WorkerRecord,
    )
    from decision_tree.count import merged
    from decision_tree.decide import decided
    from decision_tree.forest import Forest, trees_of, wordings_of
    from decision_tree.merge import findings_of, grouping_problems
    from decision_tree.merge import repaired as repaired_grouping
    from decision_tree.prompts.prompt import (
        check_prompt,
        merge_prompt,
        rephrase_prompt,
        tree_prompt,
    )
    from decision_tree.report import ANSWERS
    from decision_tree.settings.load import settings as dt_settings
    from temporalio.exceptions import (
        ActivityError,
        ApplicationError,
        is_cancelled_exception,
    )

    from agentic_factory.failure import BadOutput
    from agentic_factory.job.contract import Job
    from agentic_factory.job.outcome import JobOutcome
    from agentic_factory.step.llm.contract import LlmCall, LlmResult
    from temporal_agentic_factory.settings.load import settings
    from temporal_agentic_factory.workflows.decision_tree.activities import (
        SaveWorkerRequest,
    )
    from temporal_agentic_factory.workflows.decision_tree.activities import (
        save_answers as save_answers_activity,
    )
    from temporal_agentic_factory.workflows.decision_tree.activities import (
        save_report as save_report_activity,
    )
    from temporal_agentic_factory.workflows.decision_tree.activities import (
        save_worker as save_worker_activity,
    )
    from temporal_agentic_factory.workflows.job.child import run_job_with_structured_output
    from temporal_agentic_factory.workflows.llm.workflow import run_llm
    from temporal_agentic_factory.workflows.progress import log


@workflow.defn(name="decision_tree")
class DecisionTreeWorkflow:
    """One task, asked models x wordings x executions times, its items
    merged and counted. The task is rephrased (wording 1 is the author's
    own), every tree answers alone in the workdir and states its items,
    the answers are saved, an llm step only groups the finding ids (code
    checks and repairs the grouping), and every rare item is checked by
    one job per model. Fails, typed and final, when no tree answered or
    the merger never stated a grouping that parses."""

    @workflow.run
    async def run(self, request: DecisionTreeRequest) -> DecisionTreeOutcome:
        forest = await reworded(Forest(request=request))
        forest = await answered(forest)
        forest = await grouped(forest)
        forest = await checked(forest)
        return await save_report(forest)


async def reworded(forest: Forest) -> Forest:
    """The task's wordings: the author's first, then the rephraser's.
    Skipped when there is one variation; a rephrasing that failed for
    good goes on with the author's wording alone, and says so in the
    repairs."""
    if forest.request.variations == 1:
        forest.wordings = wordings_of(forest.request, [])
        log("wordings: 1 (the author's own)")
        return forest
    log("rephrasing the task")
    cfg = dt_settings.rephraser
    call = LlmCall.for_output(
        Wordings,
        provider=cfg.provider,
        model=cfg.model,
        prompt=rephrase_prompt(forest.request),
        timeout_sec=cfg.timeout_sec,
    )
    try:
        result = await run_llm(call)
    except ActivityError as error:
        if is_cancelled_exception(error):
            raise
        failure = activity_failure_text(error)
        await saved_worker(forest.request.output_dir, llm_record("rephrase", call, None, failure))
        forest.spend = forest.spend + Spend(jobs=1, unknown=1)
        forest.repairs.append(
            f"Rephrasing the task failed ({failure}); continuing with the author's wording alone."
        )
        forest.wordings = wordings_of(forest.request, [])
        log("rephrasing failed; continuing with the author's wording alone")
        return forest
    forest.spend = forest.spend + llm_spend(result)
    failure = ""
    try:
        rewrites = result.parsed(Wordings).wordings
    except BadOutput as error:
        failure = str(error)
        forest.repairs.append(
            f"Rephrasing the task did not parse ({error}); "
            "continuing with the author's wording alone."
        )
        rewrites = []
    await saved_worker(forest.request.output_dir, llm_record("rephrase", call, result, failure))
    forest.wordings = wordings_of(forest.request, rewrites)
    log(f"wordings: {len(forest.wordings)}")
    return forest


async def answered(forest: Forest) -> Forest:
    """Every tree at once, in the workdir, stating its items; a failed
    tree is recorded, not fatal. The answers are saved before anything
    else; when no tree answered, the run stops naming the first failure."""
    trees = trees_of(forest.request)
    ended: list[str] = []

    async def one(tree: Tree) -> Answer:
        answer = await tree_answered(forest, tree)
        ended.append(tree.name)
        log(f"trees: {len(ended)} of {len(trees)} in")
        return answer

    log(f"asking {len(trees)} trees")
    forest.answers = list(await asyncio.gather(*(one(tree) for tree in trees)))
    cfg = settings.decision_tree_activity
    answers_path: str = await workflow.execute_activity(
        save_answers_activity,
        forest,
        start_to_close_timeout=timedelta(seconds=cfg.timeout_sec),
        retry_policy=RetryPolicy(maximum_attempts=cfg.max_attempts),
        summary=ANSWERS,
    )
    log(f"answers saved: {answers_path}")
    if not forest.answered:
        first = forest.failed[0]
        raise ApplicationError(
            f"no tree answered; first failure {first.tree.name}: {first.failure}",
            type="NoAnswers",
            non_retryable=True,
        )
    return forest


async def tree_answered(forest: Forest, tree: Tree) -> Answer:
    """One tree's answer: its stated items, or the failure that stopped
    it. A job that failed for good and an output that does not validate
    alike; a cancellation is raised as it is."""
    job = tree_job(tree, forest.wordings[tree.wording - 1], forest.request.workdir)
    try:
        outcome = await run_job_with_structured_output(job, Items.model_json_schema())
    except ApplicationError as error:
        failure = failure_text(error)
        await saved_worker(forest.request.output_dir, job_record(job, None, failure))
        return Answer(tree=tree, failure=failure, spend=Spend(jobs=1, unknown=1))
    try:
        stated = Items.model_validate(outcome.output)
    except ValidationError as error:
        failure = f"StructuredOutputInvalid: {error}"
        await saved_worker(forest.request.output_dir, job_record(job, outcome, failure))
        return Answer(tree=tree, failure=failure, spend=spend_of(outcome))
    await saved_worker(forest.request.output_dir, job_record(job, outcome, ""))
    return Answer(tree=tree, items=stated.items, spend=spend_of(outcome))


def tree_job(tree: Tree, wording: str, workdir: str) -> Job:
    """One tree's job: its own wording in the workdir alone, on its model
    with the `[tree]` limits, named by the tree."""
    cfg = dt_settings.tree
    return Job(
        name=tree.name,
        prompt=tree_prompt(wording),
        workdir=workdir,
        provider=tree.model.provider,
        model=tree.model.name,
        timeout_sec=cfg.timeout_sec,
        stall_sec=cfg.stall_sec,
    )


async def grouped(forest: Forest) -> Forest:
    """The findings merged and counted: an llm step only groups the
    finding ids; code checks every id is in exactly one group, asks again
    with the problems, and after the last attempt repairs the last
    grouping that parsed. Skipped when there are no findings."""
    forest.findings = findings_of(forest.answers)
    if not forest.findings:
        log("no findings to merge")
        return forest
    log(f"merging {len(forest.findings)} findings")
    cfg = dt_settings.merger
    problems: list[str] = []
    last_parsed: Grouping | None = None
    for attempt in range(dt_settings.decision_tree.merge_attempts):
        name = f"merge/{attempt + 1}"
        log(f"merging findings, attempt {attempt + 1}")
        call = LlmCall.for_output(
            Grouping,
            provider=cfg.provider,
            model=cfg.model,
            prompt=merge_prompt(forest, problems),
            timeout_sec=cfg.timeout_sec,
        )
        try:
            result = await run_llm(call)
        except ActivityError as error:
            if is_cancelled_exception(error):
                raise
            failure = activity_failure_text(error)
            await saved_worker(forest.request.output_dir, llm_record(name, call, None, failure))
            forest.spend = forest.spend + Spend(jobs=1, unknown=1)
            problems = [f"the merger call failed: {failure}"]
            continue
        forest.spend = forest.spend + llm_spend(result)
        try:
            grouping = result.parsed(Grouping)
        except BadOutput as error:
            await saved_worker(
                forest.request.output_dir, llm_record(name, call, result, str(error))
            )
            problems = [f"the merger's output did not parse: {error}"]
            continue
        last_parsed = grouping
        problems = grouping_problems(grouping, forest.findings)
        await saved_worker(
            forest.request.output_dir,
            llm_record(name, call, result, "; ".join(problems)),
        )
        if not problems:
            forest.items = merged(
                grouping, forest.findings, forest.answers, forest.request.rare_share
            )
            log(f"merged into {len(forest.items)} items")
            return forest
    if last_parsed is None:
        answers_path = Path(forest.request.output_dir) / ANSWERS
        raise ApplicationError(
            "the merger never stated a grouping that parses; "
            f"the trees' answers are saved at {answers_path}",
            type="MergeFailed",
            non_retryable=True,
        )
    fixed, repairs = repaired_grouping(last_parsed, forest.findings)
    forest.repairs.extend(repairs)
    forest.items = merged(fixed, forest.findings, forest.answers, forest.request.rare_share)
    log(f"merged into {len(forest.items)} items after repairs")
    return forest


async def checked(forest: Forest) -> Forest:
    """Every rare item checked by one job per model, each saying why it
    was rare and voting keep or drop; a checker that failed casts no
    vote. Skipped when no item is rare."""
    if not forest.rare_items:
        log("no rare items to check")
        return forest
    log(f"checking {len(forest.rare_items)} rare items")
    results = await asyncio.gather(
        *(checker_checked(forest, model) for model in forest.request.models)
    )
    forest.checkers = [checker for checker, _ in results]
    votes = {
        model.label: checker_votes
        for model, (_, checker_votes) in zip(forest.request.models, results, strict=True)
        if checker_votes is not None
    }
    forest.items = decided(forest.items, votes)
    log("rare items checked")
    return forest


async def checker_checked(forest: Forest, model: Model) -> tuple[Checker, Votes | None]:
    """One model's check of every rare item: its votes, or its failure
    recorded with no vote. A cancellation is raised as it is."""
    job = checker_job(model, forest)
    try:
        outcome = await run_job_with_structured_output(job, Votes.model_json_schema())
    except ApplicationError as error:
        failure = failure_text(error)
        await saved_worker(forest.request.output_dir, job_record(job, None, failure))
        return (
            Checker(
                model=model.label,
                failure=failure,
                spend=Spend(jobs=1, unknown=1),
            ),
            None,
        )
    try:
        votes = Votes.model_validate(outcome.output)
    except ValidationError as error:
        failure = f"StructuredOutputInvalid: {error}"
        await saved_worker(forest.request.output_dir, job_record(job, outcome, failure))
        return (
            Checker(
                model=model.label,
                failure=failure,
                spend=spend_of(outcome),
            ),
            None,
        )
    await saved_worker(forest.request.output_dir, job_record(job, outcome, ""))
    return Checker(model=model.label, spend=spend_of(outcome)), votes


def checker_job(model: Model, forest: Forest) -> Job:
    """One model's checker job: every rare item in the workdir, on its
    model with the `[checker]` limits, named `check/<label>`."""
    cfg = dt_settings.checker
    return Job(
        name=f"check/{model.label}",
        prompt=check_prompt(forest),
        workdir=forest.request.workdir,
        provider=model.provider,
        model=model.name,
        timeout_sec=cfg.timeout_sec,
        stall_sec=cfg.stall_sec,
    )


async def save_report(forest: Forest) -> DecisionTreeOutcome:
    """The run's files saved, and the outcome the workflow returns."""
    cfg = settings.decision_tree_activity
    outcome: DecisionTreeOutcome = await workflow.execute_activity(
        save_report_activity,
        forest,
        start_to_close_timeout=timedelta(seconds=cfg.timeout_sec),
        retry_policy=RetryPolicy(maximum_attempts=cfg.max_attempts),
        summary="report",
    )
    log(f"done: {outcome.report_path}")
    return outcome


async def saved_worker(output_dir: str, record: WorkerRecord) -> None:
    """One worker's record saved under the output folder, with the
    `[decision_tree_activity]` limits, as soon as that worker has ended."""
    cfg = settings.decision_tree_activity
    await workflow.execute_activity(
        save_worker_activity,
        SaveWorkerRequest(output_dir=output_dir, record=record),
        start_to_close_timeout=timedelta(seconds=cfg.timeout_sec),
        retry_policy=RetryPolicy(maximum_attempts=cfg.max_attempts),
        summary=record.name,
    )


def job_record(job: Job, outcome: JobOutcome | None, failure: str) -> WorkerRecord:
    """One coder job's record: its prompt, provider and model from the job;
    what it submitted, its own report, its session id and its duration from
    the outcome when there is one. A job that raised for good has no outcome,
    so its output, report, session id and duration stay empty or unknown."""
    return WorkerRecord(
        name=job.name,
        provider=job.provider,
        model=job.model,
        prompt=job.prompt,
        output=outcome.output if outcome is not None else None,
        report=(
            outcome.report.model_dump(mode="json")
            if outcome is not None and outcome.report is not None
            else None
        ),
        session_id=outcome.session_id if outcome is not None else "",
        failure=failure,
        duration_sec=(
            outcome.result.duration_sec
            if outcome is not None and outcome.result is not None
            else None
        ),
        spend=spend_of(outcome) if outcome is not None else Spend(jobs=1, unknown=1),
    )


def llm_record(name: str, call: LlmCall, result: LlmResult | None, failure: str) -> WorkerRecord:
    """One llm call's record, named `name`: its prompt and provider from the
    call, what it submitted, the model that answered and its duration from
    the result when there is one. An llm call has no report and no session."""
    return WorkerRecord(
        name=name,
        provider=call.provider,
        model=result.model if result is not None and result.model else call.model,
        prompt=call.prompt,
        output=result.output if result is not None else None,
        report=None,
        session_id="",
        failure=failure,
        duration_sec=result.duration_sec if result is not None else None,
        spend=llm_spend(result) if result is not None else Spend(jobs=1, unknown=1),
    )


def spend_of(outcome: JobOutcome) -> Spend:
    """One job's cost and tokens as this app counts them; unknown when it
    has none, or only a partial sum of them."""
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


def llm_spend(result: LlmResult) -> Spend:
    """One llm call's cost and tokens as this app counts them, counted as
    one job; a call that failed is counted by its caller as unknown."""
    return Spend(
        cost_usd=result.cost_usd,
        input_tokens=result.tokens.input,
        output_tokens=result.tokens.output,
        jobs=1,
    )


def failure_text(error: ApplicationError) -> str:
    """What ended a job, as `Kind: message`."""
    return f"{error.type}: {error.message}" if error.type else error.message


def activity_failure_text(error: ActivityError) -> str:
    """What ended an llm call, as `Kind: message` when the call named one."""
    cause = error.cause
    if isinstance(cause, ApplicationError):
        return failure_text(cause)
    return f"{type(cause).__name__}: {cause}" if cause else str(error)
