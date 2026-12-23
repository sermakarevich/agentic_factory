"""The random_forest activities: the output folder opened before any model
is paid for, each worker's record saved as it ends, the trees' answers
saved before anything else can fail, and the run's report saved at the
end. Each is a one-line wrapper around the app's functions, on a thread; a
folder that cannot be used fails at once, no retry."""

import asyncio

from pydantic import BaseModel
from random_forest.contract import RandomForestOutcome, WorkerRecord
from random_forest.folder import FolderInUse
from random_forest.folder import open_folder as open_folder_at
from random_forest.forest import Forest
from random_forest.report import save_answers as save_answers_file
from random_forest.report import save_report as save_report_file
from random_forest.worker import save_worker as save_worker_file
from temporalio import activity
from temporalio.exceptions import ApplicationError


class SaveWorkerRequest(BaseModel):
    """One worker's record to save, and the run's output folder it lands in."""

    output_dir: str
    record: WorkerRecord


@activity.defn
async def open_folder(output_dir: str) -> None:
    """The output folder made ready for this run (and refused when it
    already holds one), before any model is paid for."""
    try:
        await asyncio.to_thread(open_folder_at, output_dir)
    except (FolderInUse, OSError) as error:
        raise ApplicationError(str(error), type="BadFolder", non_retryable=True) from error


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
async def save_report(forest: Forest) -> RandomForestOutcome:
    """All three of the run's files in the output folder, made if needed,
    and the outcome the workflow returns."""
    try:
        return await asyncio.to_thread(save_report_file, forest)
    except OSError as error:
        raise ApplicationError(str(error), type="BadFolder", non_retryable=True) from error
