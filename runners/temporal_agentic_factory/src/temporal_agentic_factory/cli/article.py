"""The `af run write_article` command: one sketch or topic submitted to
Temporal, waited for by default."""

from pathlib import Path
from typing import Annotated

import typer
from article.contract import ArticleOutcome, ArticleRequest, Coder
from article.settings.load import settings as article_settings
from article.settings.model import CoderSettings

from temporal_agentic_factory.cli.errors import run_coro
from temporal_agentic_factory.cli.ids import new_id
from temporal_agentic_factory.cli.options import absolute, given
from temporal_agentic_factory.cli.providers import refuse_unconfigured
from temporal_agentic_factory.client import awaited, connect
from temporal_agentic_factory.settings.load import settings
from temporal_agentic_factory.workflows.article.workflow import ArticleWorkflow, role_job
from temporal_agentic_factory.workflows.job import search_attributes


def write_article(
    sketch: Annotated[
        str | None, typer.Argument(help="the sketch (outline, notes) or just a topic")
    ] = None,
    sketch_file: Annotated[
        Path | None, typer.Option(help="read the sketch from this file instead")
    ] = None,
    name: Annotated[str | None, typer.Option(help="folder name; empty = picked")] = None,
    topic: Annotated[
        str | None,
        typer.Option(
            help="research_topics folder for the materials, made when new; empty = picked"
        ),
    ] = None,
    date: Annotated[
        str | None, typer.Option(help="YYYY-MM-DD folder prefix; default today")
    ] = None,
    media: Annotated[
        str | None, typer.Option(help="media folder for this run; default: knowledge/media")
    ] = None,
    root: Annotated[
        str | None, typer.Option(help="research_topics root; default: the vault's")
    ] = None,
    materials_per_section: Annotated[
        int | None, typer.Option(help="graded materials kept per section")
    ] = None,
    structurer_provider: Annotated[str | None, typer.Option(help="structurer's provider")] = None,
    structurer_model: Annotated[str | None, typer.Option(help="structurer's model")] = None,
    researcher_provider: Annotated[str | None, typer.Option(help="researchers' provider")] = None,
    researcher_model: Annotated[str | None, typer.Option(help="researchers' model")] = None,
    linker_provider: Annotated[str | None, typer.Option(help="links job's provider")] = None,
    linker_model: Annotated[str | None, typer.Option(help="links job's model")] = None,
    writer_provider: Annotated[str | None, typer.Option(help="writer's provider")] = None,
    writer_model: Annotated[str | None, typer.Option(help="writer's model")] = None,
    detach: Annotated[
        bool, typer.Option("--detach", help="submit and print the workflow id without waiting")
    ] = False,
    workflow_id: Annotated[
        str | None,
        typer.Option(
            help="workflow id to start with; reusing one is idempotent. Empty = generated"
        ),
    ] = None,
) -> None:
    """Submit one sketch or topic to Temporal, researched and written up as
    an article in <media>/<date>-<name>/ (media: knowledge/media in the
    vault unless --media), its materials filed under research_topics/<topic>.
    Waits and prints the outcome as JSON, or with --detach prints the
    workflow id. Options left out keep the settings defaults. Refused when
    neither or both of SKETCH and --sketch-file are given, or a role's
    provider has no providers table in settings."""
    if (sketch is None) == (sketch_file is None):
        raise typer.BadParameter("give the sketch as an argument or --sketch-file, not both")
    text = sketch_file.read_text(encoding="utf-8") if sketch_file else sketch
    request = ArticleRequest(
        sketch=text or "",
        **given(
            {
                "name": name,
                "topic": topic,
                "date": date,
                "media": absolute(media) if media else None,
                "root": absolute(root) if root else None,
                "materials_per_section": materials_per_section,
            }
        ),
        structurer=coder(structurer_provider, structurer_model, article_settings.structurer),
        researcher=coder(researcher_provider, researcher_model, article_settings.researcher),
        linker=coder(linker_provider, linker_model, article_settings.linker),
        writer=coder(writer_provider, writer_model, article_settings.writer),
    )
    refuse_unconfigured(
        request.structurer.provider,
        request.researcher.provider,
        request.linker.provider,
        request.writer.provider,
    )
    result = run_coro(_started(request, workflow_id, detach))
    typer.echo(result if isinstance(result, str) else result.model_dump_json(indent=2))


def coder(provider: str | None, model: str | None, defaults: CoderSettings) -> Coder:
    """The role's coder: the options given, the settings for the rest. A new
    provider without a model runs on the harness's default one."""
    if provider is None:
        return Coder(provider=defaults.provider, model=model or defaults.model)
    return Coder(provider=provider, model=model or "")


def label_of(request: ArticleRequest) -> str:
    """The run's name in the UI: the folder name, else the sketch's first line."""
    first = next((line for line in request.sketch.splitlines() if line.strip()), "")
    return request.name or first.strip("# ").strip()


async def _started(
    request: ArticleRequest, workflow_id: str | None, detach: bool
) -> str | ArticleOutcome:
    """The article workflow started; its id when detached, else its outcome
    once it is done. The UI columns show the writer's coder, the name is the
    folder (or the sketch's first line until the structure picks one)."""
    label = label_of(request)
    job = role_job("write", "", request.writer, article_settings.writer)
    client = await connect()
    handle = await client.start_workflow(
        ArticleWorkflow.run,
        request,
        id=new_id("article", label, workflow_id),
        task_queue=settings.temporal.task_queue,
        search_attributes=search_attributes.at_start(job, label),
        static_summary=label,
    )
    if detach:
        typer.echo(f"started {handle.id}", err=True)
        return handle.id
    return await awaited(handle)
