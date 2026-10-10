"""The `af llm` command: one request to a model, run right here (no
Temporal), the way a workflow's llm step runs it. For trying a prompt, for
scripts, and as the call a harness of one's own is built from."""

import json
import sys
from pathlib import Path
from typing import Annotated

import typer

from agentic_factory.callback import Callback
from agentic_factory.step.llm import engine
from agentic_factory.step.llm.catalog import llm_for
from agentic_factory.step.llm.contract import LlmCall, LlmResult
from temporal_agentic_factory.cli.errors import run_coro
from temporal_agentic_factory.cli.options import given


def llm(
    prompt: Annotated[str | None, typer.Argument(help="the prompt; `-` reads stdin")] = None,
    provider: Annotated[str | None, typer.Option(help="claude | opencode")] = None,
    model: Annotated[str | None, typer.Option(help="empty = the provider's default")] = None,
    system: Annotated[str | None, typer.Option(help="the system prompt")] = None,
    schema: Annotated[
        Path | None, typer.Option(help="JSON schema file the answer must match")
    ] = None,
    timeout_sec: Annotated[int | None, typer.Option(help="the call's own limit")] = None,
    workdir: Annotated[str | None, typer.Option(help="where the CLI runs")] = None,
    as_json: Annotated[
        bool, typer.Option("--json", help="print the whole result as JSON, not the answer")
    ] = False,
) -> None:
    """Ask a model once, with no tools, and print its answer. With --schema
    the answer is the JSON object; the bill goes to stderr."""
    text = sys.stdin.read() if prompt in (None, "-") else prompt
    if not text or not text.strip():
        raise typer.BadParameter("an empty prompt")
    fields = given(
        {
            "provider": provider,
            "model": model,
            "system_prompt": system,
            "timeout_sec": timeout_sec,
            "workdir": workdir,
        }
    )
    if schema is not None:
        fields["output_schema"] = json.loads(schema.read_text())
    call = LlmCall(prompt=text, **fields)
    result = run_coro(engine.run(call, Callback(), llm_for(call.provider)))
    typer.echo(_shown(result, as_json))
    typer.echo(_bill(result), err=True)


def _shown(result: LlmResult, as_json: bool) -> str:
    if as_json:
        return result.model_dump_json(indent=2)
    if result.output is not None:
        return json.dumps(result.output, indent=2)
    return result.text


def _bill(result: LlmResult) -> str:
    tokens = result.tokens
    return (
        f"{result.model}: {tokens.input} in, {tokens.output} out, "
        f"{tokens.cache_read} cache read, {tokens.cache_write} cache write, "
        f"${result.cost_usd:.4f}, {result.duration_sec:.1f}s"
    )
