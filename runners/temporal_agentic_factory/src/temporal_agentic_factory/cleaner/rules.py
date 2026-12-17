"""Which listed runs one rule deletes, and what a clean returns.

Pure: no Temporal call. A run of another type, or one still running, is never
selected, whatever the list holds. Completed and continued-as-new runs count
as completed; every other closed status (failed, timed out, terminated,
canceled) as failed. Each kind keeps its newest runs, by close time (start
time when a run has none). A run older than `delete_older_than_days` is
selected whatever its keep counts: the age bound unions with the keep counts,
so everything older than three days goes even when it is among the newest.
One clean asks for at most `max_deletes` deletes per rule, oldest first:
a delete only queues a task on the server, so a run stays listed until that
task is done, and asking again for every listed run each clean floods the
queue faster than it drains.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from pydantic import BaseModel
from temporalio.client import WorkflowExecutionStatus

from temporal_agentic_factory.settings.model import CleanRule

COMPLETED_STATUSES = (WorkflowExecutionStatus.COMPLETED, WorkflowExecutionStatus.CONTINUED_AS_NEW)
OLDEST = datetime.min.replace(tzinfo=UTC)


class ListedRun(Protocol):
    """The fields of a listed execution the selection reads."""

    @property
    def workflow_type(self) -> str: ...

    @property
    def status(self) -> WorkflowExecutionStatus | None: ...

    @property
    def close_time(self) -> datetime | None: ...

    @property
    def start_time(self) -> datetime: ...


@dataclass(frozen=True)
class Selection[R: ListedRun]:
    """The runs one rule deletes, completed and failed apart."""

    completed: list[R]
    failed: list[R]


class TypeCleaned(BaseModel):
    """What a clean did to one workflow type: runs deleted by kind, failed calls,
    and old runs left for a later clean by the `max_deletes` cap."""

    workflow_type: str
    completed: int = 0
    failed: int = 0
    errors: int = 0
    left: int = 0


class CleanSummary(BaseModel):
    """What a clean did, one entry per rule."""

    types: list[TypeCleaned]


def runs_to_delete[R: ListedRun](runs: list[R], rule: CleanRule) -> Selection[R]:
    """The closed runs of the rule's type beyond its newest `keep_completed`
    and `keep_failed`, plus every closed run older than `delete_older_than_days`."""
    closed = [run for run in runs if _closed_of_type(run, rule.workflow_type)]
    completed = [run for run in closed if run.status in COMPLETED_STATUSES]
    failed = [run for run in closed if run.status not in COMPLETED_STATUSES]
    keep_completed = {id(run) for run in _newest_first(completed)[: rule.keep_completed]}
    keep_failed = {id(run) for run in _newest_first(failed)[: rule.keep_failed]}
    cutoff = _cutoff(rule)
    return Selection(
        completed=[
            run for run in completed if id(run) not in keep_completed or _older_than(run, cutoff)
        ],
        failed=[run for run in failed if id(run) not in keep_failed or _older_than(run, cutoff)],
    )


def capped[R: ListedRun](selection: Selection[R], limit: int) -> tuple[Selection[R], int]:
    """At most `limit` of the selected runs, oldest first of either kind; and how many are left."""
    oldest = _newest_first(selection.completed + selection.failed)[::-1][:limit]
    kept = {id(run) for run in oldest}
    left = len(selection.completed) + len(selection.failed) - len(oldest)
    return Selection(
        completed=[run for run in selection.completed if id(run) in kept],
        failed=[run for run in selection.failed if id(run) in kept],
    ), left


def _closed_of_type(run: ListedRun, workflow_type: str) -> bool:
    """True for a run of `workflow_type` that has closed."""
    status = run.status
    return (
        run.workflow_type == workflow_type
        and status is not None
        and status != WorkflowExecutionStatus.RUNNING
    )


def _cutoff(rule: CleanRule) -> datetime | None:
    """Older than this counts as too old; None when the rule has no age bound."""
    if rule.delete_older_than_days is None:
        return None
    return datetime.now(UTC) - timedelta(days=rule.delete_older_than_days)


def _older_than(run: ListedRun, cutoff: datetime | None) -> bool:
    """True when the rule has an age bound and the run closed before it."""
    if cutoff is None:
        return False
    return (run.close_time or run.start_time or OLDEST) < cutoff


def _newest_first[R: ListedRun](runs: list[R]) -> list[R]:
    """By close time, or start time when a run has none, newest first."""
    return sorted(runs, key=lambda run: run.close_time or run.start_time or OLDEST, reverse=True)
