import json
from datetime import UTC, datetime
from time import monotonic

from agentic_factory.callback import Callback
from agentic_factory.event import Event, EventKind
from agentic_factory.step.llm.client import LlmClient, LlmReply
from agentic_factory.step.llm.contract import LlmCall, LlmResult
from agentic_factory.step.llm.defaults import with_default_model, workdir_of


async def run(call: LlmCall, callback: Callback, client: LlmClient) -> LlmResult:
    """Run one llm step to its end: send it, show the answer to the callback
    (as events; a step has no start and end of its own), and either return
    the result or raise the `JobFailed` subclass that says why there is
    none. The caller picks the client (`llm_for`). The client's timeout is
    the call's own."""
    call = with_default_model(call, client)
    started = monotonic()
    reply = await client.complete(call, workdir_of(call))
    await callback.on_event(_reply_as_event(EventKind.AI, reply))
    await callback.on_event(_reply_as_event(EventKind.FINISHED, reply))
    return LlmResult(
        text=reply.text,
        output=reply.output,
        model=call.model,
        tokens=reply.tokens,
        cost_usd=reply.cost_usd,
        duration_sec=monotonic() - started,
    )


def _reply_as_event(kind: EventKind, reply: LlmReply) -> Event:
    """The reply as one event: the object (or the text) for AI, the bill only for FINISHED."""
    content = ""
    if kind == EventKind.AI:
        content = json.dumps(reply.output) if reply.output is not None else reply.text
    return Event(
        kind=kind,
        at=datetime.now(tz=UTC),
        content=content,
        usage=reply.tokens,
        cost_usd=reply.cost_usd,
    )
