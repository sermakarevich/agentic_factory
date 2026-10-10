"""The run's progress log on its page in the Temporal UI: the workflow's
current details (`workflow.set_current_details`), rendered as markdown.
Every step of a workflow appends one timestamped line, so the page reads as
a log of where the run has been, not only where it is. It is workflow
metadata, not history: it costs nothing on replay and is lost when the
runner that holds the run forgets it, which a replay rebuilds."""

from temporalio import workflow

KEEP = 80  # lines kept; the oldest go first, the page stays readable
STAMP = "%H:%M:%S"


def log(line: str) -> None:
    """`line` appended to the run's log in the UI, with the workflow's time
    (`workflow.now()`, never the wall clock) in the runner's local zone, as
    the UI shows event times."""
    stamp = workflow.now().astimezone().strftime(STAMP)
    workflow.set_current_details(appended(workflow.get_current_details(), stamp, line))


def appended(details: str, stamp: str, line: str) -> str:
    """`details` with one more `- stamp line` at the end, the oldest lines
    dropped past `KEEP`. Pure, so it is testable without a workflow."""
    lines = [*details.splitlines(), f"- {stamp} {line}"] if details else [f"- {stamp} {line}"]
    return "\n".join(lines[-KEEP:])
