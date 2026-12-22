"""The decision_tree activities: each worker's record saved as it ends, the
trees' answers saved before anything else can fail, and the run's report
saved at the end. Each is a one-line wrapper around the app's functions, on
a thread; a folder that cannot be written fails at once, no retry."""

import asyncio

from decision_tree.contract import DecisionTreeOutcome, WorkerRecord
from decision_tree.forest import Forest
from decision_tree.report import save_answers as save_answers_file
from decision_tree.report import save_report as save_report_file
from decision_tree.worker import save_worker as save_worker_file
from pydantic import BaseModel
from temporalio import activity
from temporalio.exceptions import ApplicationError


class SaveWorkerRequest(BaseModel):
    """One worker's record to save, and the run's output folder it lands in."""

    output_dir: str
    record: WorkerRecord


@activity.defn
async def save_worker(request: SaveWorkerRequest) -> str:
    """One worker's json and markdown in `<output_dir>/workers/`, made if
    needed: the json path."""
    try:
        return await asyncio.to_thread(save_worker_file, request.output_dir, request.record)
    except OSError as error:
        raise ApplicationError(str(error), type="BadFolder", non_retryable=True) from error


@activity.defn
async def save_answers(forest: Forest) -> str:
    """`answers.json` in the output folder, made if needed: its path."""
    try:
        return await asyncio.to_thread(save_answers_file, forest)
    except OSError as error:
        raise ApplicationError(str(error), type="BadFolder", non_retryable=True) from error


@activity.defn
async def save_report(forest: Forest) -> DecisionTreeOutcome:
    """All three of the run's files in the output folder, made if needed,
    and the outcome the workflow returns."""
    try:
        return await asyncio.to_thread(save_report_file, forest)
    except OSError as error:
        raise ApplicationError(str(error), type="BadFolder", non_retryable=True) from error
