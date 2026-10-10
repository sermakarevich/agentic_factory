from temporalio import activity

from agentic_factory.callback import Callback
from agentic_factory.failure import JobFailed
from agentic_factory.step.llm import engine
from agentic_factory.step.llm.catalog import llm_for
from agentic_factory.step.llm.contract import LlmCall, LlmResult
from temporal_agentic_factory.workflows.failure import to_application_error


@activity.defn
async def llm(call: LlmCall) -> LlmResult:
    """The app's llm step with the client of the call's provider. One short
    call; its events go nowhere, as the answer is the result. A failure
    keeps its type, so a bad output is not retried blindly and a rate limit
    sets the next try's delay."""
    client = llm_for(call.provider)
    try:
        return await engine.run(call, Callback(), client)
    except JobFailed as failure:
        raise to_application_error(failure) from failure
