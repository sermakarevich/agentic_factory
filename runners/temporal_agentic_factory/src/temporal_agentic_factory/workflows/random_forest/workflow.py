"""The random_forest workflow: one list-type task asked many times under
small variations, its items merged and counted. The contract, prompts,
merge checks, counts, votes and reports are the `random_forest` app's;
this module orders them on Temporal, one small function per stage."""

import asyncio
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path

from pydantic import BaseModel, ValidationError
from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from random_forest.contract import (
        Answer,
        Checker,
        Grouping,
        Items,
        MergedItem,
        Model,
        RandomForestOutcome,
        RandomForestRequest,
        Spend,
        Tree,
        Vote,
        Votes,
        Wordings,
        WorkerRecord,
    )
    from random_forest.count import merged
    from random_forest.decide import decided, missing_votes
    from random_forest.forest import Forest, rare_batches, trees_of, wordings_of
    from random_forest.merge import findings_of, grouping_problems
    from random_forest.merge import repaired as repaired_grouping
    from random_forest.prompts.prompt import (
        check_prompt,
        merge_prompt,
        rephrase_prompt,
        tree_prompt,
    )
    from random_forest.report import ANSWERS
    from random_forest.settings.load import settings as rf_settings
    from temporalio.exceptions import (
        ActivityError,
        ApplicationError,
        is_cancelled_exception,
    )

    from agentic_factory.failure import BadOutput
    from agentic_factory.job.contract import Job
    from agentic_factory.job.outcome import JobOutcome, verdict_of
    from agentic_factory.job.report.contract import Verdict
    from agentic_factory.step.llm.contract import LlmCall, LlmResult
    from temporal_agentic_factory.settings.load import settings
    from temporal_agentic_factory.workflows.job.child import (
        outcome_of,
        run_job_with_structured_output,
    )
    from temporal_agentic_factory.workflows.llm.workflow import run_llm
    from temporal_agentic_factory.workflows.progress import log
    from temporal_agentic_factory.workflows.random_forest.activities import (
        SaveWorkerRequest,
    )
    from temporal_agentic_factory.workflows.random_forest.activities import (
        open_folder as open_folder_activity,
    )
    from temporal_agentic_factory.workflows.random_forest.activities import (
        save_answers as save_answers_activity,
    )
    from temporal_agentic_factory.workflows.random_forest.activities import (
        save_report as save_report_activity,
    )
    from temporal_agentic_factory.workflows.random_forest.activities import (
        save_worker as save_worker_activity,
    )


@workflow.defn(name="random_forest")
class RandomForestWorkflow:
    """One task, asked models x wordings x executions times, its items
    merged and counted. The task is rephrased (wording 1 is the author's
    own), every tree answers alone in the workdir and states its items,
    the answers are saved, an llm step only groups the finding ids (code
    checks and repairs the grouping), and every rare item is checked by
    one job per model. Fails, typed and final, when no tree answered or
    the merger never stated a grouping that parses."""

    @workflow.run
    async def run(self, request: RandomForestRequest) -> RandomForestOutcome:
        forest = await opened(Forest(request=request))
        forest = await reworded(forest)
        forest = await answered(forest)
        forest = await grouped(forest)
        forest = await checked(forest)
        return await save_report(forest)


async def opened(forest: Forest) -> Forest:
    """The output folder checked and made ready, before any model is paid
    for: a folder that already holds a run fails here, at once."""
    cfg = settings.random_forest_activity
    await workflow.execute_activity(
        open_folder_activity,
        forest.request.output_dir,
        start_to_close_timeout=timedelta(seconds=cfg.timeout_sec),
        retry_policy=RetryPolicy(maximum_attempts=cfg.max_attempts),
        summary="output folder",
    )
    log(f"output folder ready: {forest.request.output_dir}")
    return forest


async def reworded(forest: Forest) -> Forest:
    """The task's wordings: the author's first, then the rephraser's.
    Skipped when there is one variation; a rephrasing that failed for
    good goes on with the author's wording alone, and says so in the
    notes. Too few different wordings back is noted too, unless the
    rephrasing already has a failure note."""
    if forest.request.variations == 1:
        forest.wordings = wordings_of(forest.request, [])
        log("wordings: 1 (the author's own)")
        return forest
    log("rephrasing the task")
    cfg = rf_settings.rephraser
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
        await saved_worker(forest, llm_record("rephrase", call, None, failure))
        forest.llm_spend = forest.llm_spend + Spend(jobs=1, unknown=1)
        forest.notes.append(
            f"Rephrasing the task failed ({failure}); continuing with the author's wording alone."
        )
        forest.wordings = wordings_of(forest.request, [])
        log("rephrasing failed; continuing with the author's wording alone")
        return forest
    forest.llm_spend = forest.llm_spend + llm_spend(result)
    failure = ""
    try:
        rewrites = result.parsed(Wordings).wordings
    except BadOutput as error:
        failure = str(error)
        forest.notes.append(
            f"Rephrasing the task did not parse ({error}); "
            "continuing with the author's wording alone."
        )
        rewrites = []
    await saved_worker(forest, llm_record("rephrase", call, result, failure))
    forest.wordings = wordings_of(forest.request, rewrites)
    _note_too_few_wordings(forest, failure)
    log(f"wordings: {len(forest.wordings)}")
    return forest


def _note_too_few_wordings(forest: Forest, failure: str) -> None:
    """The note for too few different wordings back, when the rephrasing
    itself did not already fail: the rest of the wordings repeat."""
    if failure:
        return
    different = len(set(forest.wordings))
    if different < forest.request.variations:
        forest.notes.append(
            f"{different} different wordings for {forest.request.variations} asked; the rest repeat"
        )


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
    cfg = settings.random_forest_activity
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
    stated, outcome, failure = await job_output_or_failure(forest, job, Items)
    if stated is None:
        return Answer(tree=tree, failure=failure, spend=_spend_or_unknown(outcome))
    return Answer(tree=tree, items=stated.items, spend=_spend_or_unknown(outcome))


async def job_output_or_failure[Shape: BaseModel](
    forest: Forest, job: Job, shape: type[Shape]
) -> tuple[Shape | None, JobOutcome | None, str]:
    """One job turned into its stated output or its failure, shared by the
    trees and the checkers: the worker's record saved either way, with the
    job's own outcome (its report, session id and spend) kept on a failure
    when the error carries it. Valid output whose own verdict is `failed`
    is a failure (`ReportedFailed: <its problems>`), its raw output kept
    in the record; `partial` counts as answered and is noted with what the
    report lists as not done; any other verdict counts as done."""
    try:
        outcome = await run_job_with_structured_output(job, shape.model_json_schema())
    except ApplicationError as error:
        failure = failure_text(error)
        failed_outcome = outcome_of(error)
        await saved_worker(forest, job_record(job, failed_outcome, failure))
        return None, failed_outcome, failure
    try:
        stated = shape.model_validate(outcome.output)
    except ValidationError as error:
        failure = f"StructuredOutputInvalid: {error}"
        await saved_worker(forest, job_record(job, outcome, failure))
        return None, outcome, failure
    verdict = verdict_of(outcome)
    if verdict is Verdict.FAILED:
        problems = outcome.report.problems if outcome.report is not None else []
        failure = f"ReportedFailed: {'; '.join(problems)}"
        await saved_worker(forest, job_record(job, outcome, failure))
        return None, outcome, failure
    await saved_worker(forest, job_record(job, outcome, ""))
    if verdict is Verdict.PARTIAL and outcome.report is not None:
        forest.notes.append(
            f"{job.name} reported partial; not done: {'; '.join(outcome.report.not_done)}"
        )
    return stated, outcome, ""


def tree_job(tree: Tree, wording: str, workdir: str) -> Job:
    """One tree's job: its own wording in the workdir alone, on its model
    with the `[tree]` limits, named by the tree."""
    cfg = rf_settings.tree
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
    with the problems, and after the last attempt repairs the best
    grouping that parsed (the fewest problems; on a tie the later one).
    Skipped when there are no findings."""
    forest.findings = findings_of(forest.answers)
    if not forest.findings:
        log("no findings to merge")
        return forest
    log(f"merging {len(forest.findings)} findings")
    cfg = rf_settings.merger
    problems: list[str] = []
    best_parsed: tuple[int, Grouping] | None = None
    for attempt in range(rf_settings.random_forest.merge_attempts):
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
            await saved_worker(forest, llm_record(name, call, None, failure))
            forest.llm_spend = forest.llm_spend + Spend(jobs=1, unknown=1)
            problems = [f"the merger call failed: {failure}"]
            continue
        forest.llm_spend = forest.llm_spend + llm_spend(result)
        try:
            grouping = result.parsed(Grouping)
        except BadOutput as error:
            await saved_worker(forest, llm_record(name, call, result, str(error)))
            problems = [f"the merger's output did not parse: {error}"]
            continue
        problems = grouping_problems(grouping, forest.findings)
        if best_parsed is None or len(problems) <= best_parsed[0]:
            best_parsed = (len(problems), grouping)
        await saved_worker(forest, llm_record(name, call, result, "; ".join(problems)))
        if not problems:
            forest.items = merged(
                grouping, forest.findings, forest.answers, forest.request.rare_share
            )
            log(f"merged into {len(forest.items)} items")
            return forest
    if best_parsed is None:
        answers_path = Path(forest.request.output_dir) / ANSWERS
        raise ApplicationError(
            "the merger never stated a grouping that parses; "
            f"the trees' answers are saved at {answers_path}",
            type="MergeFailed",
            non_retryable=True,
        )
    fixed, repairs = repaired_grouping(best_parsed[1], forest.findings)
    forest.notes.extend(repairs)
    forest.items = merged(fixed, forest.findings, forest.answers, forest.request.rare_share)
    log(f"merged into {len(forest.items)} items after repairs")
    return forest


async def checked(forest: Forest) -> Forest:
    """Every rare item checked by each model in batches of at most
    `[checker] max_items`, each saying why it was rare and voting keep or
    drop; a checker batch that failed casts no vote for its items. Skipped
    when no item is rare."""
    if not forest.rare_items:
        log("no rare items to check")
        return forest
    batches = rare_batches(forest.rare_items, rf_settings.checker.max_items)
    total_jobs = len(forest.request.models) * len(batches)
    ended: list[str] = []

    async def one(
        model: Model,
        batch: list[MergedItem],
        earlier: list[MergedItem],
        batch_index: int,
    ) -> tuple[int, Checker, Votes | None]:
        result = await checker_batch_checked(
            forest, model, batch, earlier, batch_index, len(batches)
        )
        ended.append(f"{model.label}/b{batch_index}")
        log(f"checkers: {len(ended)} of {total_jobs} in")
        return batch_index, *result

    log(f"checking {len(forest.rare_items)} rare items ({len(batches)} batch(es) per model)")
    batch_results = await asyncio.gather(
        *(
            one(model, batch, earlier, batch_index)
            for model in forest.request.models
            for batch_index, (batch, earlier) in enumerate(_batches_with_earlier(batches), start=1)
        )
    )
    per_model = _merged_checkers(forest.request.models, batch_results, len(batches))
    forest.checkers = [checker for checker, _ in per_model]
    votes = {
        model.label: checker_votes
        for model, (_, checker_votes) in zip(forest.request.models, per_model, strict=True)
        if checker_votes is not None
    }
    forest.items = decided(forest.items, votes, asked=len(forest.request.models))
    log("rare items checked")
    return forest


def _batches_with_earlier(
    batches: list[list[MergedItem]],
) -> list[tuple[list[MergedItem], list[MergedItem]]]:
    """Each batch paired with all rare items from earlier batches, for
    duplicate-target context."""
    earlier: list[MergedItem] = []
    paired: list[tuple[list[MergedItem], list[MergedItem]]] = []
    for batch in batches:
        paired.append((batch, list(earlier)))
        earlier.extend(batch)
    return paired


async def checker_batch_checked(
    forest: Forest,
    model: Model,
    batch: list[MergedItem],
    earlier: list[MergedItem],
    batch_index: int,
    total_batches: int,
) -> tuple[Checker, Votes | None]:
    """One checker batch for one model: its votes for the batch's items, or
    its failure recorded with no vote and every item in the batch missing. A
    cancellation is raised as it is."""
    job = checker_job(model, forest, batch, earlier, batch_index, total_batches)
    stated, outcome, failure = await job_output_or_failure(forest, job, Votes)
    spend = _spend_or_unknown(outcome)
    if stated is None:
        return (
            Checker(
                model=model.label,
                failure=failure,
                missing=[item.id for item in batch],
                spend=spend,
            ),
            None,
        )
    batch_ids = {item.id for item in batch}
    scoped = Votes(votes=[vote for vote in stated.votes if vote.item in batch_ids])
    return (
        Checker(
            model=model.label,
            missing=missing_votes(batch, scoped),
            spend=spend,
        ),
        scoped,
    )


def _merged_checkers(
    models: list[Model],
    batch_results: list[tuple[int, Checker, Votes | None]],
    total_batches: int,
) -> list[tuple[Checker, Votes | None]]:
    """Combine each model's batch outcomes into one Checker and one Votes
    object (None only when every batch for that model failed)."""
    per_model: list[tuple[Checker, Votes | None]] = []
    for model_index, model in enumerate(models):
        start = model_index * total_batches
        group = batch_results[start : start + total_batches]
        failures: list[str] = []
        missing: list[str] = []
        votes: list[Vote] = []
        any_ok = False
        spend = Spend()
        for batch_index, checker, batch_votes in group:
            spend = spend + checker.spend
            missing.extend(checker.missing)
            if checker.failure:
                failures.append(
                    checker.failure if total_batches == 1 else f"b{batch_index}: {checker.failure}"
                )
            if batch_votes is not None:
                any_ok = True
                votes.extend(batch_votes.votes)
        merged_checker = Checker(
            model=model.label,
            failure="; ".join(failures),
            missing=missing,
            spend=spend,
        )
        per_model.append((merged_checker, Votes(votes=votes) if any_ok else None))
    return per_model


def checker_job(
    model: Model,
    forest: Forest,
    batch: Sequence[MergedItem] | None = None,
    earlier: Sequence[MergedItem] = (),
    batch_index: int = 1,
    total_batches: int = 1,
) -> Job:
    """One model's checker job: one batch of rare items in the workdir, on
    its model with the `[checker]` limits, named `check/<label>` (or
    `check/<label>/b<n>` when split into batches)."""
    cfg = rf_settings.checker
    name = f"check/{model.label}" if total_batches == 1 else f"check/{model.label}/b{batch_index}"
    return Job(
        name=name,
        prompt=check_prompt(forest, batch, earlier),
        workdir=forest.request.workdir,
        provider=model.provider,
        model=model.name,
        timeout_sec=cfg.timeout_sec,
        stall_sec=cfg.stall_sec,
    )


async def save_report(forest: Forest) -> RandomForestOutcome:
    """The run's files saved, and the outcome the workflow returns."""
    cfg = settings.random_forest_activity
    outcome: RandomForestOutcome = await workflow.execute_activity(
        save_report_activity,
        forest,
        start_to_close_timeout=timedelta(seconds=cfg.timeout_sec),
        retry_policy=RetryPolicy(maximum_attempts=cfg.max_attempts),
        summary="report",
    )
    log(f"done: {outcome.report_path}")
    return outcome


async def saved_worker(forest: Forest, record: WorkerRecord) -> None:
    """One worker's record saved under the output folder, with the
    `[random_forest_activity]` limits, as soon as that worker has ended.
    A record that cannot be saved does not stop the run: it is logged and
    noted on the forest, and the run goes on without it. A cancellation is
    raised as it is."""
    cfg = settings.random_forest_activity
    try:
        await workflow.execute_activity(
            save_worker_activity,
            SaveWorkerRequest(output_dir=forest.request.output_dir, record=record),
            start_to_close_timeout=timedelta(seconds=cfg.timeout_sec),
            retry_policy=RetryPolicy(maximum_attempts=cfg.max_attempts),
            summary=record.name,
        )
    except ActivityError as error:
        if is_cancelled_exception(error):
            raise
        note = (
            f"Saving worker {record.name} failed ({activity_failure_text(error)}); "
            "the run went on without its record."
        )
        forest.notes.append(note)
        log(note)


def job_record(job: Job, outcome: JobOutcome | None, failure: str) -> WorkerRecord:
    """One coder job's record: its prompt, provider and model from the job;
    what it submitted, its own report, its session id and its duration from
    the outcome when there is one. A job that raised for good may still
    carry its outcome on the error, and keeps it here; with no outcome at
    all, its output, report, session id and duration stay empty or
    unknown."""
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
        spend=_spend_or_unknown(outcome),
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
        cache_read_tokens=result.tokens.cache_read,
        cache_write_tokens=result.tokens.cache_write,
        jobs=1,
        unknown=0 if result.usage_known else 1,
    )


def llm_spend(result: LlmResult) -> Spend:
    """One llm call's cost and tokens as this app counts them, counted as
    one job; a result with no tokens at all and no cost is unknown, and a
    call that failed is counted by its caller as unknown."""
    tokens = result.tokens
    nothing_back = (
        tokens.input == 0
        and tokens.output == 0
        and tokens.cache_read == 0
        and tokens.cache_write == 0
        and result.cost_usd == 0
    )
    return Spend(
        cost_usd=result.cost_usd,
        input_tokens=tokens.input,
        output_tokens=tokens.output,
        cache_read_tokens=tokens.cache_read,
        cache_write_tokens=tokens.cache_write,
        jobs=1,
        unknown=1 if nothing_back else 0,
    )


def _spend_or_unknown(outcome: JobOutcome | None) -> Spend:
    """One job's spend, or one unknown job when the job left no outcome."""
    return spend_of(outcome) if outcome is not None else Spend(jobs=1, unknown=1)


def failure_text(error: ApplicationError) -> str:
    """What ended a job, as `Kind: message`."""
    return f"{error.type}: {error.message}" if error.type else error.message


def activity_failure_text(error: ActivityError) -> str:
    """What ended an llm call, as `Kind: message` when the call named one."""
    cause = error.cause
    if isinstance(cause, ApplicationError):
        return failure_text(cause)
    return f"{type(cause).__name__}: {cause}" if cause else str(error)
