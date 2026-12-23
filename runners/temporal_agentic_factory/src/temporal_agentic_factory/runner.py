from collections.abc import Callable
from typing import Any

from factory_settings.shared import shared
from factory_store.store import Store
from temporalio.worker import Worker

from temporal_agentic_factory.cleaner.clean import clean_history
from temporal_agentic_factory.cleaner.workflow import CleanerWorkflow
from temporal_agentic_factory.client import connect
from temporal_agentic_factory.settings.load import settings
from temporal_agentic_factory.watchers.beads.tick import BeadsPollActivity
from temporal_agentic_factory.watchers.beads.workflow import BeadsPollWorkflow
from temporal_agentic_factory.workflows.article.activities import (
    list_topics,
    locate_article,
    read_materials,
)
from temporal_agentic_factory.workflows.article.workflow import ArticleWorkflow
from temporal_agentic_factory.workflows.autocode.activities import (
    autocode_branch,
    autocode_check,
    autocode_commit,
    autocode_folders_without_tests,
    autocode_missing_files,
    autocode_old_tests,
    autocode_test_hashes,
)
from temporal_agentic_factory.workflows.autocode.workflow import AutocodeWorkflow
from temporal_agentic_factory.workflows.distill.activities import fetch_source, verify_entry
from temporal_agentic_factory.workflows.distill.workflow import DistillWorkflow
from temporal_agentic_factory.workflows.job.record import RecordActivity
from temporal_agentic_factory.workflows.job.session import SessionActivity
from temporal_agentic_factory.workflows.job.submission import SubmissionActivity
from temporal_agentic_factory.workflows.job.workflow import JobWorkflow
from temporal_agentic_factory.workflows.judge.activity import judge
from temporal_agentic_factory.workflows.llm.activity import llm
from temporal_agentic_factory.workflows.random_forest.activities import (
    open_folder,
    save_answers,
    save_report,
    save_worker,
)
from temporal_agentic_factory.workflows.random_forest.workflow import RandomForestWorkflow
from temporal_agentic_factory.workflows.research.activities import (
    locate_target,
    read_candidates,
    write_ledger,
)
from temporal_agentic_factory.workflows.research.workflow import ResearchWorkflow
from temporal_agentic_factory.workflows.tutorial.activities import locate_tutorial
from temporal_agentic_factory.workflows.tutorial.workflow import TutorialWorkflow


async def serve(identity: str) -> None:
    """Poll the main task queue until stopped, as `identity` to the server:
    every workflow and the quick activities. Coder runs wait on their
    provider's queue for `af coders`. The process's one store is made here,
    given to every activity, and closed when the polling ends."""
    client = await connect()
    store = Store.from_url(shared.store.url)
    try:
        worker = Worker(
            client,
            task_queue=settings.temporal.task_queue,
            identity=identity,
            workflows=[
                JobWorkflow,
                DistillWorkflow,
                ResearchWorkflow,
                TutorialWorkflow,
                ArticleWorkflow,
                AutocodeWorkflow,
                RandomForestWorkflow,
                BeadsPollWorkflow,
                CleanerWorkflow,
            ],
            activities=_activities(store),
            max_concurrent_activities=settings.runner.max_concurrent_activities,
        )
        await worker.run()
    finally:
        await store.dispose()


def _activities(store: Store) -> list[Callable[..., Any]]:
    return [
        SessionActivity(store).create_session,
        SubmissionActivity(store).ask_for_submission,
        SubmissionActivity(store).read_submission,
        RecordActivity(store).record_job,
        fetch_source,
        verify_entry,
        judge,
        llm,
        locate_target,
        read_candidates,
        write_ledger,
        locate_tutorial,
        list_topics,
        locate_article,
        read_materials,
        autocode_branch,
        autocode_commit,
        autocode_check,
        autocode_missing_files,
        autocode_old_tests,
        autocode_folders_without_tests,
        autocode_test_hashes,
        open_folder,
        save_answers,
        save_report,
        save_worker,
        BeadsPollActivity().poll,
        clean_history,
    ]
