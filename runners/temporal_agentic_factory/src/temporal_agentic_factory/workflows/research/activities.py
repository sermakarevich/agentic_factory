"""The research activities: the run's folder made, the candidates file read,
the ledger written. The first two fail at once on a bad input, no retry:
another try meets the same input."""

from pathlib import Path

from pydantic import BaseModel
from research.contract import Discovered, ResearchRequest
from research.ledger import ledger, merged
from research.run import Research, ensured_target_dir
from temporalio import activity
from temporalio.exceptions import ApplicationError


class LocateRequest(BaseModel):
    """The request and the run's date: the folder is `<root>/research/<date>`."""

    request: ResearchRequest
    run_date: str


@activity.defn
async def locate_target(request: LocateRequest) -> str:
    """The root checked to be an existing topic folder, then the run's
    folder made under it: its absolute path."""
    root = request.request.root
    if not Path(root).is_dir():
        raise ApplicationError(
            f"the topic folder {root} does not exist: make it first",
            type="BadTopic",
            non_retryable=True,
        )
    return str(ensured_target_dir(request.request, request.run_date))


@activity.defn
async def read_candidates(path: str) -> Discovered:
    """The candidates at `path`, validated as the discover job wrote them."""
    try:
        return Discovered.model_validate_json(Path(path).read_text())
    except (OSError, ValueError) as error:
        raise ApplicationError(
            f"candidates file {path} cannot be read: {error}",
            type="BadCandidates",
            non_retryable=True,
        ) from error


@activity.defn
async def write_ledger(research: Research) -> str:
    """The run's ledger (`sources.md`) written from the ranking and the
    distill outcomes, merged with the one an earlier run left in the same
    folder: its absolute path."""
    path = Path(research.target_dir) / "sources.md"
    existing = path.read_text() if path.exists() else ""
    path.write_text(merged(existing, ledger(research)))
    return str(path)
