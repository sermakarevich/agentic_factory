"""The `af run random_forest` command: one task submitted to Temporal to be
asked many times, waited for by default."""

from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError
from random_forest.contract import RandomForestOutcome, RandomForestRequest
from random_forest.folder import FolderInUse, open_folder
from random_forest.forest import trees_of
from random_forest.settings.load import settings as rf_settings

from agentic_factory.step.llm.catalog import LLMS
from temporal_agentic_factory.cli.errors import fail, run_coro
from temporal_agentic_factory.cli.ids import new_id
from temporal_agentic_factory.cli.options import absolute, given
from temporal_agentic_factory.cli.providers import refuse_unconfigured
from temporal_agentic_factory.client import awaited, connect
from temporal_agentic_factory.settings.load import settings
from temporal_agentic_factory.workflows.job import search_attributes
from temporal_agentic_factory.workflows.random_forest.workflow import (
    RandomForestWorkflow,
    tree_job,
)


def random_forest(
    prompt: Annotated[str | None, typer.Argument(help="the task, in your own wording")] = None,
    prompt_file: Annotated[
        Path | None, typer.Option(help="read the task from this file instead")
    ] = None,
    models: Annotated[
        str | None, typer.Option(help="comma-separated models; empty = settings")
    ] = None,
    variations: Annotated[int | None, typer.Option(help="wordings per model")] = None,
    executions: Annotated[
        int | None, typer.Option(help="times each model answers each wording")
    ] = None,
    workdir: Annotated[str, typer.Option(help="folder the trees work in")] = ".",
    output_dir: Annotated[
        str | None, typer.Option(help="folder for this run's files; default under the output root")
    ] = None,
    rare_share: Annotated[
        float | None, typer.Option(help="at or below this share of trees an item is rare")
    ] = None,
    detach: Annotated[
        bool, typer.Option("--detach", help="submit and print the workflow id without waiting")
    ] = False,
    workflow_id: Annotated[
        str | None,
        typer.Option(
            help="workflow id to start with; also names the default output folder, so an id "
            "used before is refused (its folder holds that run). Empty = generated"
        ),
    ] = None,
) -> None:
    """Submit one task to Temporal, asked models x wordings x executions
    times, its items merged and counted. Waits and prints the outcome as
    JSON, or with --detach prints the workflow id. Options left out keep
    the settings defaults. Refused when neither or both of PROMPT and
    --prompt-file are given, the workdir does not exist, the request is
    invalid, a tree model's provider has no providers table in settings,
    an llm provider used is unknown, or the output folder already holds
    a run."""
    if (prompt is None) == (prompt_file is None):
        raise typer.BadParameter(
            "give the task as PROMPT or with --prompt-file: one of them, not both"
        )
    try:
        text = prompt_file.read_text(encoding="utf-8") if prompt_file else prompt or ""
    except OSError as error:
        fail(str(error))
    workdir_abs = absolute(workdir)
    if not Path(workdir_abs).is_dir():
        fail(f"workdir {workdir_abs!r} does not exist or is not a folder")
    first = first_line(text)
    wid = new_id("random-forest", first, workflow_id)
    output_abs = (
        absolute(output_dir)
        if output_dir
        else absolute(str(Path(rf_settings.random_forest.output_root).expanduser() / wid))
    )
    try:
        request = RandomForestRequest(
            prompt=text,
            workdir=workdir_abs,
            output_dir=output_abs,
            **given(
                {
                    "models": models_of(models),
                    "variations": variations,
                    "executions": executions,
                    "rare_share": rare_share,
                }
            ),
        )
    except ValidationError as error:
        fail(
            "; ".join(
                ": ".join(
                    part
                    for part in (
                        ".".join(str(p) for p in err["loc"]),
                        err["msg"].removeprefix("Value error, "),
                    )
                    if part
                )
                for err in error.errors()
            )
        )
    refuse_unconfigured(*[model.provider for model in request.models])
    refuse_unknown_llms(request)
    try:
        open_folder(output_abs)
    except (FolderInUse, OSError) as error:
        fail(str(error))
    result = run_coro(_started(request, wid, first, detach))
    typer.echo(result if isinstance(result, str) else result.model_dump_json(indent=2))


def refuse_unknown_llms(request: RandomForestRequest) -> None:
    """Exit with a clean error for an llm provider that is not a known llm:
    the merger's always, the rephraser's only when there is more than one
    wording (with one, nothing rephrases)."""
    checks = [("merger", rf_settings.merger.provider)]
    if request.variations > 1:
        checks.append(("rephraser", rf_settings.rephraser.provider))
    for role, provider in checks:
        if provider not in LLMS:
            fail(
                f"llm provider {provider!r} for the {role} is not known;"
                f" one of {', '.join(sorted(LLMS))}"
            )


def models_of(models: str | None) -> list[str] | None:
    """The `--models` option as model texts: comma-separated, blanks dropped.
    Nothing given — or only commas and blanks — keeps the settings' models."""
    if models is None:
        return None
    parts = [part.strip() for part in models.split(",") if part.strip()]
    return parts or None


def first_line(prompt: str) -> str:
    """The prompt's first line: its first non-blank line, stripped."""
    return next((line.strip() for line in prompt.splitlines() if line.strip()), "")


async def _started(
    request: RandomForestRequest, wid: str, first: str, detach: bool
) -> str | RandomForestOutcome:
    """The random_forest workflow started; its id when detached, else its
    outcome once it is done. The UI columns show the first tree's job, the
    name is the prompt's first line."""
    job = tree_job(trees_of(request)[0], request.prompt, request.workdir)
    client = await connect()
    handle = await client.start_workflow(
        RandomForestWorkflow.run,
        request,
        id=wid,
        task_queue=settings.temporal.task_queue,
        search_attributes=search_attributes.at_start(job, first),
        static_summary=first,
    )
    if detach:
        typer.echo(f"started {handle.id}", err=True)
        return handle.id
    return await awaited(handle)
